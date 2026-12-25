"""HTTP + WebSocket API for the app. Protocol: docs/api.md.

Everything is refused without a member token except OPEN_PATHS. The gate is raw
ASGI and denies by default, so a new route is protected without remembering to.
"""
from __future__ import annotations

import array
import asyncio
import contextlib
import json
import logging
import sys
import time
from collections import Counter
from typing import Callable

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from .engine import SAMPLE_RATE, EngineError
from .line_login import LineRejected, LineUnavailable
from .modes import MODES, messages_for, modes_for
from .mt_prompts import back_messages, has_wrong_script, hearing_warnings, is_question
from .store import Member, Store, StoreError
from .tts import VoiceError, Voices

log = logging.getLogger("jelly_mobile")

OPEN_PATHS = {("POST", "/v1/auth/line"), ("GET", "/healthz")}
MAX_BODY = 16_384
MAX_AUDIO_S = 60
MIN_AUDIO_S = 0.2                      # an accidental tap
SILENCE_PEAK = 330                     # 1% of full scale; Qwen3-ASR hears "嗯。" in silence
MAX_TEXT = 2_000
MAX_WAITING = 4                        # finished utterances queued on one connection
MAX_CONNECTIONS = 3                    # per member; B.2 opens one per microphone

MAX_TTS_TEXT = 500
MAX_SPEAKING = 3                       # per member

# (id_token) -> (LINE user id, name)
Verifier = Callable[[str], tuple[str, str]]


class MemberGate:
    def __init__(self, app, store: Store):
        self.app = app
        self.store = store

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] == "http" and (scope["method"], scope["path"]) in OPEN_PATHS:
            return await self.app(scope, receive, send)
        auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        member = self.store.member_for_token(token) if token else None
        if member is None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"error": "unauthorized"}, 401)(scope, receive, send)
            return
        scope["jm_member"], scope["jm_token"] = member, token
        await self.app(scope, receive, send)


def _silent(pcm: bytes) -> bool:
    samples = array.array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    return max(max(samples), -min(samples)) < SILENCE_PEAK


async def _json_body(request: Request) -> dict:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(413)
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise HTTPException(400)
    return data


def _me(member: Member) -> dict:
    return {"id": member.id, "name": member.name, "page": member.page, "modes": modes_for(member.page)}


def _admin(request: Request) -> Member:
    member: Member = request.scope["jm_member"]
    if member.page != "admin":
        raise HTTPException(403)
    return member


def create_app(store: Store, engine, verify_line: Verifier | None = None, voices: Voices | None = None):
    """`verify_line` is None until the LINE channel exists: LINE login answers 503."""
    @contextlib.asynccontextmanager
    async def lifespan(_):
        loading = asyncio.create_task(voices.start()) if voices else None
        yield
        if voices:
            loading.cancel()
            voices.stop()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    connections: Counter[int] = Counter()
    speaking: Counter[int] = Counter()

    @app.exception_handler(StoreError)
    async def store_error(_: Request, e: StoreError):
        return JSONResponse({"error": e.code, "message": str(e)},
                            403 if e.code == "invite_required" else 409 if e.code == "full" else 400)

    @app.get("/healthz")
    async def healthz():
        return JSONResponse({"engine": engine.status}, 200 if engine.status in ("ready", "off") else 503)

    @app.post("/v1/auth/line")
    async def auth_line(request: Request):
        if verify_line is None:
            raise HTTPException(503, "ยังไม่ได้ตั้งค่า LINE Login")
        body = await _json_body(request)
        id_token, invite = body.get("id_token"), body.get("invite")
        if not isinstance(id_token, str) or not (invite is None or isinstance(invite, str)):
            raise HTTPException(400)
        try:
            sub, name = await run_in_threadpool(verify_line, id_token)
        except LineRejected:
            raise HTTPException(401, "LINE ไม่ยืนยันตัวตนนี้")
        except LineUnavailable:
            raise HTTPException(502, "ติดต่อ LINE ไม่ได้ ลองใหม่อีกครั้ง")
        member = store.login_line(sub, name, invite)
        return {"token": store.issue_token(member.id), **_me(member)}

    @app.get("/v1/me")
    async def me(request: Request):
        return _me(request.scope["jm_member"])

    @app.post("/v1/invites")
    async def create_invite(request: Request):
        _admin(request)
        page = (await _json_body(request)).get("page")
        code, expires = store.create_invite(page if isinstance(page, str) else "")
        return {"code": code, "page": page, "expires_at": expires}

    @app.get("/v1/members")
    async def members(request: Request):
        _admin(request)
        return [{"id": m.id, "name": m.name, "page": m.page} for m in store.members()]

    @app.delete("/v1/members/{member_id}")
    async def remove_member(request: Request, member_id: int):
        if _admin(request).id == member_id:
            raise HTTPException(409, "ลบบัญชีของตัวเองไม่ได้")
        if not store.remove_member(member_id):
            raise HTTPException(404)
        return {"removed": member_id}

    @app.get("/v1/voices")
    async def list_voices():
        return voices.list() if voices else []

    @app.post("/v1/tts")
    async def tts(request: Request):
        member: Member = request.scope["jm_member"]
        body = await _json_body(request)
        text, voice = body.get("text"), voices.get(body.get("voice")) if voices else None
        if voice is None:
            raise HTTPException(404, "ไม่มีเสียงนี้")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TTS_TEXT:
            raise HTTPException(400, f"ข้อความต้องยาว 1-{MAX_TTS_TEXT} ตัวอักษร")
        if speaking[member.id] >= MAX_SPEAKING:
            raise HTTPException(429, "กำลังสร้างเสียงอยู่หลายประโยค รอสักครู่")

        async def audio():
            speaking[member.id] += 1
            try:
                async with contextlib.aclosing(voice.speak(text.strip())) as chunks:
                    async for chunk in chunks:
                        yield chunk
            finally:
                speaking[member.id] -= 1

        stream = audio()
        try:
            first = await anext(stream)          # so a failure is still an HTTP error
        except (VoiceError, StopAsyncIteration):
            raise HTTPException(503, "สร้างเสียงไม่สำเร็จ")

        async def rest():
            async with contextlib.aclosing(stream):
                yield first
                try:
                    async for chunk in stream:
                        yield chunk
                except VoiceError:
                    log.warning("voice stopped halfway: %s", voice.voice.id)
                    raise

        return StreamingResponse(rest(), media_type="application/octet-stream",
                                 headers={"X-Sample-Rate": str(voice.sr), "Cache-Control": "no-store"})

    @app.websocket("/v1/session")
    async def session(sock: WebSocket):
        member: Member = sock.scope["jm_member"]
        if connections[member.id] >= MAX_CONNECTIONS:
            await sock.close(1008)
            return
        connections[member.id] += 1
        try:
            await sock.accept()
            await Session(sock, store, engine).run()
        finally:
            connections[member.id] -= 1

    return MemberGate(app, store)


class Session:
    """One WebSocket. Utterances are handled one at a time and answered in order.

    That is also what keeps the queue fair: each connection has at most one
    request in the engine, so the engine's first-come-first-served queue goes
    round the connections.
    """

    def __init__(self, sock: WebSocket, store: Store, engine):
        self.sock, self.store, self.engine = sock, store, engine
        self.jobs: asyncio.Queue = asyncio.Queue(maxsize=MAX_WAITING)
        self.recording: dict | None = None       # {"id", "mode", "pcm"} between start and end

    async def run(self) -> None:
        worker = asyncio.create_task(self._work())
        try:
            while (msg := await self.sock.receive())["type"] != "websocket.disconnect":
                if msg.get("bytes") is not None:
                    await self._audio(msg["bytes"])
                elif not await self._control(msg.get("text") or ""):
                    await self.sock.close(1008)
                    return
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def _send(self, kind: str, uid, **fields) -> None:
        await self.sock.send_text(json.dumps({"type": kind, "id": uid, **fields}, ensure_ascii=False))

    async def _error(self, uid, code: str) -> None:
        await self._send("error", uid, code=code)

    async def _audio(self, chunk: bytes) -> None:
        rec = self.recording
        if rec is None:                          # late frames of an utterance already refused
            return
        rec["pcm"] += chunk
        if len(rec["pcm"]) > MAX_AUDIO_S * SAMPLE_RATE * 2:
            self.recording = None
            await self._error(rec["id"], "too_long")

    async def _control(self, raw: str) -> bool:
        """False: the member was removed or the token expired, so hang up."""
        try:
            m = json.loads(raw)
        except ValueError:
            m = None
        if not isinstance(m, dict):
            await self._error(None, "bad_message")
            return True
        kind, uid = m.get("type"), m.get("id")
        if not isinstance(uid, (str, int)) or len(str(uid)) > 64:
            await self._error(None, "bad_message")
        elif kind in ("start", "text"):
            member = self.store.member_for_token(self.sock.scope["jm_token"])
            if member is None:
                return False
            self.recording = None                # a new utterance replaces an unfinished one
            mode, text = m.get("mode"), m.get("text")
            if not isinstance(mode, str) or mode not in modes_for(member.page):
                await self._error(uid, "mode_not_allowed")
            elif kind == "start":
                self.recording = {"id": uid, "mode": mode, "pcm": bytearray()}
            elif not MODES[mode].text_input:
                await self._error(uid, "audio_required")
            elif not isinstance(text, str) or not text.strip():
                await self._error(uid, "empty")
            elif len(text) > MAX_TEXT:
                await self._error(uid, "too_long")
            else:
                await self._enqueue(uid, mode, text.strip())
        elif kind == "end":
            rec, self.recording = self.recording, None
            if rec is None or rec["id"] != uid:
                return True                      # already refused; the app has the error
            pcm = bytes(rec["pcm"][:len(rec["pcm"]) // 2 * 2])
            if len(pcm) < MIN_AUDIO_S * SAMPLE_RATE * 2 or _silent(pcm):
                await self._error(uid, "empty")
            else:
                await self._enqueue(uid, rec["mode"], pcm)
        elif kind == "cancel":
            self.recording = None
        else:
            await self._error(uid, "bad_message")
        return True

    async def _enqueue(self, uid, mode: str, source: str | bytes) -> None:
        try:
            self.jobs.put_nowait((uid, mode, source, time.perf_counter()))
        except asyncio.QueueFull:
            await self._error(uid, "busy")

    async def _work(self) -> None:
        while True:
            uid, mode, source, t0 = await self.jobs.get()
            try:
                await self._translate(uid, MODES[mode], source, t0)
            except EngineError as e:
                # Only codes the app knows; the rest goes to the log. Never log what was said.
                code = str(e) if str(e) in ("engine_down", "too_long") else "failed"
                log.warning("utterance failed: mode=%s %s", mode, e)
                await self._error(uid, code)

    async def _translate(self, uid, mode, source: str | bytes, t0: float) -> None:
        if isinstance(source, bytes):
            text = await self.engine.asr(source, mode.asr_lang)
            await self._send("asr", uid, text=text)
            if not text:
                await self._error(uid, "empty")
                return
        else:
            text = source
        heard = text
        for step in mode.steps:
            text = await self.engine.mt(messages_for(step, text))
            await self._send("normalized" if step[0] == "norm" else "mt", uid, text=text)
        check = await self._check(mode, heard, text) if mode.confirm else {}
        await self._send("done", uid, text=text, lang=mode.target, confirm=mode.confirm, **check,
                         ms=round((time.perf_counter() - t0) * 1000))

    async def _check(self, mode, heard: str, text: str) -> dict:
        """What the speaker needs to see before letting the translation be spoken."""
        warn = hearing_warnings(heard) if mode.steps[0] == ("norm", "kaifeng") else []
        if mode.target == mode.spoken:           # A.1: they can read the result itself
            return {"back": None, "question": is_question(text), "warn": warn}
        for messages in (back_messages(text, mode.target, mode.spoken),
                         messages_for(("clinic", mode.target, mode.spoken), text)):
            back = await self.engine.mt(messages)
            if not has_wrong_script(back, mode.spoken):
                break
        else:                                    # mixed languages both times: nothing the speaker can check
            back = None
        zh = text if mode.target == "zh" else back or ""
        return {"back": back, "question": is_question(zh), "warn": warn}
