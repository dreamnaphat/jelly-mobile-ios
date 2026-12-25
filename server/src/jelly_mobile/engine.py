"""ASR and MT, each in its own process, behind two async calls.

Same shape as bench/concurrency.py, which is what was measured:
  ASR process  one request at a time, first come first served
  MT process   continuous batching: a new request joins the batch already decoding

The parent never imports MLX, so everything except the two mlx_* workers also
runs on Windows (with the fake_* workers).
"""
from __future__ import annotations

import asyncio
import itertools
import multiprocessing as mp
import os
import queue
import tempfile
import threading
import time
import wave
from pathlib import Path

SAMPLE_RATE = 16_000                   # PCM16 mono, what the phone sends
MAX_TOKENS = 1024                      # a 60 s utterance must not be cut off

# Jelly's model folder is read-only for this project.
MODELS = Path(os.environ.get("JM_MODELS", "/Users/dream2/projects/jelly/models"))
ASR_MODEL = os.environ.get("JM_ASR_MODEL", "qwen3-asr-1.7b-8bit")      # 8-bit, never 4-bit
# Thai has its own recognizer (docs/benchmarks.md section 13), made by scripts/convert_typhoon.py.
THAI_ASR = Path(os.environ.get("JM_THAI_ASR", Path(__file__).resolve().parents[2] / "models/typhoon-asr-1.7b-mlx-8bit"))
MT_MODEL = os.environ.get("JM_MT_MODEL", "qwen3.6-35b-a3b-4bit")


class EngineError(Exception):
    pass


# ---------------------------------------------------------------- workers ----
# In:  ASR (rid, pcm16 bytes, language) · MT (rid, chat messages) · None = stop
# Out: ("ready", name) · ("ok", rid, text) · ("err", rid, message)

def _run_worker(worker, q_in, q_out) -> None:
    """Exit with the server even if it was killed: an orphan would keep ~20 GB wired."""
    def watch():
        mp.parent_process().join()
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()
    worker(q_in, q_out)


def model_gb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*.safetensors")) / 1024**3


def _wire(gb: float) -> None:
    import mlx.core as mx
    cap = int(mx.device_info().get("max_recommended_working_set_size", 0))
    want = int((gb * 1.25 + 2) * 1024**3)
    mx.set_wired_limit(min(want, cap) if cap else want)


def mlx_asr_worker(q_in, q_out) -> None:
    import mlx_audio.stt.models.base  # noqa: F401  (import first: breaks mlx_audio.stt's circular import)
    from mlx_audio.stt.utils import load_model
    path = MODELS / ASR_MODEL
    _wire(model_gb(path) + model_gb(THAI_ASR))
    model, thai = load_model(str(path)), load_model(str(THAI_ASR))
    q_out.put(("ready", "asr"))
    while (job := q_in.get()) is not None:
        rid, pcm, lang = job
        fd, wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(wav, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SAMPLE_RATE)
                w.writeframes(pcm)
            if lang == "Thai":                   # Typhoon was trained with exactly this system text
                out = thai.generate(wav, language=lang, system_prompt="Thai", max_tokens=MAX_TOKENS, verbose=False)
            else:
                out = model.generate(wav, language=lang, max_tokens=MAX_TOKENS, verbose=False)
            q_out.put(("ok", rid, (getattr(out, "text", "") or "").strip()))
        except Exception as e:
            q_out.put(("err", rid, type(e).__name__))
        finally:
            os.unlink(wav)                       # speech never stays on disk


def mlx_mt_worker(q_in, q_out) -> None:
    from mlx_lm import load
    from mlx_lm.generate import BatchGenerator
    from mlx_lm.sample_utils import make_sampler
    path = MODELS / MT_MODEL
    _wire(model_gb(path) + 2)
    model, tok = load(str(path))
    gen = BatchGenerator(model, max_tokens=MAX_TOKENS, sampler=make_sampler(temp=0.0),
                         stop_tokens=[[t] for t in set(tok.eos_token_ids)],
                         prefill_batch_size=8, completion_batch_size=32)

    def tokens(messages):
        p = tok.apply_chat_template(messages, add_generation_prompt=True,
                                    tokenize=False, enable_thinking=False)
        return tok.encode(p, add_special_tokens=False)

    q_out.put(("ready", "mt"))
    active: dict[int, tuple[int, list[int]]] = {}
    stop = False
    while not (stop and not active):
        jobs = []
        if not active:
            jobs.append(q_in.get())
        while True:                              # everything else already waiting joins now
            try:
                jobs.append(q_in.get_nowait())
            except queue.Empty:
                break
        if None in jobs:
            stop = True
            jobs = [j for j in jobs if j is not None]
        if jobs:
            uids = gen.insert([tokens(m) for _, m in jobs], [MAX_TOKENS] * len(jobs))
            for uid, (rid, _) in zip(uids, jobs):
                active[uid] = (rid, [])
        if not active:
            continue
        _, resps = gen.next()
        for r in resps:
            if r.uid not in active:
                continue
            rid, out = active[r.uid]
            if r.finish_reason != "stop":
                out.append(r.token)
            if r.finish_reason is not None:
                del active[r.uid]
                if r.finish_reason == "length":  # a cut-off translation must not look complete
                    q_out.put(("err", rid, "too_long"))
                else:
                    q_out.put(("ok", rid, tok.decode(out).strip()))
    gen.close()


def fake_asr_worker(q_in, q_out) -> None:
    q_out.put(("ready", "asr"))
    while (job := q_in.get()) is not None:
        rid, pcm, lang = job
        time.sleep(0.1)
        q_out.put(("ok", rid, f"[{lang} {len(pcm) / 2 / SAMPLE_RATE:.1f}s]"))


def fake_mt_worker(q_in, q_out) -> None:
    q_out.put(("ready", "mt"))
    while (job := q_in.get()) is not None:
        rid, messages = job
        time.sleep(0.1)
        q_out.put(("ok", rid, f"<{messages[-1]['content']}>"))


# ---------------------------------------------------------------- parent -----

class NoEngine:
    """serve --voices-only: no ASR or MT."""
    status = "off"

    def start(self) -> None: ...

    def stop(self) -> None: ...

    async def asr(self, pcm: bytes, lang: str) -> str:
        raise EngineError("engine_down")

    async def mt(self, messages: list[dict]) -> str:
        raise EngineError("engine_down")


class Engine:
    def __init__(self, asr_worker=mlx_asr_worker, mt_worker=mlx_mt_worker):
        ctx = mp.get_context("spawn")
        self._out = ctx.Queue()
        self._in = {"asr": ctx.Queue(), "mt": ctx.Queue()}
        self._procs = {
            "asr": ctx.Process(target=_run_worker, args=(asr_worker, self._in["asr"], self._out), daemon=True),
            "mt": ctx.Process(target=_run_worker, args=(mt_worker, self._in["mt"], self._out), daemon=True)}
        self._ids = itertools.count()
        self._pending: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
        self._lock = threading.Lock()
        self._loaded: set[str] = set()
        self._stopping = False
        self._dead = False

    def start(self) -> None:
        for p in self._procs.values():
            p.start()
        threading.Thread(target=self._read, daemon=True).start()

    def stop(self) -> None:
        self._stopping = True
        for q in self._in.values():
            q.put(None)
        for p in self._procs.values():
            p.join(timeout=10)
            if p.is_alive():
                p.terminate()

    @property
    def status(self) -> str:
        if self._dead:
            return "down"
        return "ready" if self._loaded == {"asr", "mt"} else "loading"

    async def asr(self, pcm: bytes, lang: str) -> str:
        return await self._ask("asr", pcm, lang)

    async def mt(self, messages: list[dict]) -> str:
        return await self._ask("mt", messages)

    async def _ask(self, stage: str, *payload) -> str:
        loop = asyncio.get_running_loop()
        fut, rid = loop.create_future(), next(self._ids)
        with self._lock:                         # so _fail_all cannot miss this request
            if self._dead:
                raise EngineError("engine_down")
            self._pending[rid] = (loop, fut)
        self._in[stage].put((rid, *payload))
        try:
            return await fut
        finally:
            with self._lock:
                self._pending.pop(rid, None)

    def _read(self) -> None:
        while not self._stopping:
            try:
                msg = self._out.get(timeout=0.5)
            except queue.Empty:
                if not self._stopping and any(not p.is_alive() for p in self._procs.values()):
                    self._fail_all()
                    return
                continue
            if msg[0] == "ready":
                self._loaded.add(msg[1])
                continue
            kind, rid, text = msg
            with self._lock:
                waiter = self._pending.get(rid)
            if waiter:                           # None: the caller hung up
                self._resolve(waiter, text, None if kind == "ok" else EngineError(text))

    def _fail_all(self) -> None:
        with self._lock:
            self._dead = True
            waiters = list(self._pending.values())
        for w in waiters:
            self._resolve(w, "", EngineError("engine_down"))

    @staticmethod
    def _resolve(waiter, text: str, error: Exception | None) -> None:
        loop, fut = waiter

        def done():
            if fut.done():
                return
            if error:
                fut.set_exception(error)
            else:
                fut.set_result(text)

        try:
            loop.call_soon_threadsafe(done)
        except RuntimeError:                     # that event loop has already closed
            pass
