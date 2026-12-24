"""Voices made on this Mac: starts one tts_worker.py per model and streams its audio."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

from .engine import MODELS

log = logging.getLogger("jelly_mobile")

SERVER = Path(__file__).resolve().parents[2]
LOAD_TIMEOUT_S = 120
# Reference clips are recordings of people: they stay outside the repo.
JELLY = MODELS.parent
TH_REF = os.environ.get("JM_TH_REF", str(JELLY / "recordings/voice_ref/th_female_c009_eq_trim.wav"))
TH_REF_TEXT = os.environ.get("JM_TH_REF_TEXT", "เมื่อฉันรักใครสักคนอย่างอ่อนโยนและมันดูสดใส")
ZH_REF = os.environ.get("JM_ZH_REF", str(JELLY / "eval/smoke/ref_zh.wav"))
ZH_REF_TEXT = os.environ.get("JM_ZH_REF_TEXT", "各位弟兄姐妹，欢迎大家来到今天的聚会，希望大家都能明白今天的信息。")


class VoiceError(Exception):
    pass


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    lang: str
    engine: str
    python: str = sys.executable
    model: str = ""
    ref_audio: str = ""
    ref_text: str = ""

    def missing(self) -> str | None:
        return next((p for p in (self.python, self.model, self.ref_audio) if p and not Path(p).exists()), None)


_NEW, _F5 = (str(SERVER / v / "bin/python") for v in (".venv-newtts", ".venv-tts"))
VOICES = (
    Voice("th-zonos", "ZONOS3 (ใหม่ เร็ว)", "th", "zonos", _NEW, str(SERVER / "models/ZONOS3-Mini"), TH_REF, TH_REF_TEXT),
    Voice("th-f5", "F5 / JaiTTS (ตัวเดิม)", "th", "f5", _F5, str(MODELS / "jaitts-f5tts"), TH_REF, TH_REF_TEXT),
    Voice("zh-qwen", "Qwen3-TTS", "zh", "qwen", _NEW, str(MODELS / "qwen3-tts-0.6b-base-4bit"), ZH_REF, ZH_REF_TEXT),
)
FAKE_VOICES = (Voice("th-fake", "เสียงทดสอบ", "th", "fake"), Voice("zh-fake", "เสียงทดสอบ", "zh", "fake"))


class _Worker:
    def __init__(self, voice: Voice):
        self.voice = voice
        self.sr = 0
        self.proc: asyncio.subprocess.Process | None = None
        self._ids = itertools.count()
        self._waiting: dict[int, asyncio.Queue] = {}
        self._lock = asyncio.Lock()

    @property
    def ready(self) -> bool:
        return self.sr > 0

    async def ensure(self) -> None:
        """Start it, or start it again if it died."""
        async with self._lock:
            if self.ready:
                return
            v = self.voice
            args = [str(Path(__file__).with_name("tts_worker.py")), v.engine]
            for flag, value in (("--model", v.model), ("--ref-audio", v.ref_audio), ("--ref-text", v.ref_text)):
                args += [flag, value] if value else []
            self.proc = await asyncio.create_subprocess_exec(
                v.python, *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            try:
                hello = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), LOAD_TIMEOUT_S))
            except (ValueError, asyncio.TimeoutError):
                self.stop()
                log.warning("voice %s did not start", v.id)
                raise VoiceError("voice_down")
            self.sr = hello["sr"]
            self._reader = asyncio.create_task(self._read(self.proc))

    def stop(self) -> None:
        self.sr = 0
        if self.proc and self.proc.returncode is None:
            self.proc.kill()

    async def _read(self, proc) -> None:
        try:
            while line := await proc.stdout.readline():
                m = json.loads(line)
                data = await proc.stdout.readexactly(m["n"]) if "n" in m else None
                if q := self._waiting.get(m["id"]):
                    q.put_nowait(data if data else VoiceError("failed") if "error" in m else None)
        except (asyncio.IncompleteReadError, ValueError):
            pass
        self.sr = 0
        for q in self._waiting.values():
            q.put_nowait(VoiceError("voice_down"))

    def _tell(self, obj: dict) -> None:
        self.proc.stdin.write(json.dumps(obj).encode() + b"\n")

    async def speak(self, text: str) -> AsyncIterator[bytes]:
        await self.ensure()
        rid, q, finished = next(self._ids), asyncio.Queue(), False
        self._waiting[rid] = q
        try:
            self._tell({"id": rid, "text": text})
            while (item := await q.get()) is not None:
                if isinstance(item, VoiceError):
                    finished = True
                    raise item
                yield item
            finished = True
        finally:
            del self._waiting[rid]
            if not finished and self.ready:       # the listener hung up
                self._tell({"cancel": rid})


class Voices:
    def __init__(self, voices=VOICES):
        self._workers = {}
        for v in voices:
            if gone := v.missing():
                print(f"ข้ามเสียง {v.id}: ไม่พบ {gone}", file=sys.stderr, flush=True)
            else:
                self._workers[v.id] = _Worker(v)

    async def start(self) -> None:
        await asyncio.gather(*(w.ensure() for w in self._workers.values()), return_exceptions=True)

    def stop(self) -> None:
        for w in self._workers.values():
            w.stop()

    def list(self) -> list[dict]:
        return [{"id": w.voice.id, "name": w.voice.name, "lang": w.voice.lang, "ready": w.ready}
                for w in self._workers.values()]

    def get(self, voice_id) -> _Worker | None:
        return self._workers.get(voice_id) if isinstance(voice_id, str) else None
