"""One voice model in its own process. Started by tts.py, never imported by the server.

Runs under a different Python (server/.venv-newtts or .venv-tts), because these models
need other package versions than ASR/MT. So: standard library + that venv only.

stdin:   one JSON per line   {"id", "text"} | {"cancel": id}      EOF = exit
stdout:  one JSON per line   {"ready", "sr"} | {"id", "n"} + n bytes PCM16 | {"id", "done"} | {"id", "error"}

Text and audio stay in memory: nothing is written to disk or logged.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading

_ipc = os.fdopen(os.dup(1), "wb", buffering=0)   # model libraries print to stdout
os.dup2(2, 1)

import numpy as np  # noqa: E402

SEED = 1234


def send(obj: dict, data: bytes = b"") -> None:
    if data:
        obj["n"] = len(data)
    buf = memoryview(json.dumps(obj).encode() + b"\n" + data)
    while buf:                                    # a raw pipe may take only part of it
        buf = buf[_ipc.write(buf):]


class Zonos:
    interleave = True                             # each stream keeps its own state
    gain = 1.7                                    # comes out ~half as loud as F5

    def __init__(self, a):
        from mlx_audio.tts import load
        self.m = load(a.model)
        self.sr = self.m.sample_rate
        self.speaker = self.m.extract_speaker_embedding(a.ref_audio)

    def stream(self, text):
        # temp 0.3 misread least in bench/thai_tts.py; speed= counts bytes, so it slows Thai down
        for r in self.m.generate(text=text, lang_code="th", speaker_embedding=self.speaker, seed=SEED,
                                 temperature=0.3, stream=True, streaming_interval=0.3):
            yield np.array(r.audio)


class Qwen:
    interleave = False
    gain = 1.0

    def __init__(self, a):
        from mlx_audio.tts import load
        self.m, self.a = load(a.model), a
        self.sr = self.m.sample_rate

    def stream(self, text):
        import mlx.core as mx
        mx.random.seed(SEED)
        for r in self.m.generate(text=text, lang_code="chinese", ref_audio=self.a.ref_audio,
                                 ref_text=self.a.ref_text, temperature=0.3, stream=True,
                                 streaming_interval=0.5, verbose=False):
            yield np.array(r.audio)


class F5:
    """Same settings as bench/f5_worker.py (chosen by ear in Jelly). Whole sentence at once."""
    interleave = False
    gain = 1.0
    sr = 24_000

    def __init__(self, a):
        from importlib.resources import files

        from f5_tts.infer.utils_infer import infer_process, load_model, load_vocoder, preprocess_ref_audio_text
        from hydra.utils import get_class
        from omegaconf import OmegaConf
        cfg = OmegaConf.load(str(files("f5_tts").joinpath("configs/F5TTS_v1_Base.yaml")))
        self.mel = cfg.model.mel_spec.mel_spec_type
        self.vocoder = load_vocoder(vocoder_name=self.mel)
        self.model = load_model(get_class(f"f5_tts.model.{cfg.model.backbone}"), cfg.model.arch,
                                os.path.join(a.model, "model.pt"), mel_spec_type=self.mel,
                                vocab_file=os.path.join(a.model, "vocab.txt"))
        self.ref = preprocess_ref_audio_text(a.ref_audio, a.ref_text, show_info=lambda *_: None)
        self.infer = infer_process

    def stream(self, text):
        audio, _, _ = self.infer(*self.ref, text, self.model, self.vocoder, mel_spec_type=self.mel,
                                 nfe_step=8, speed=1.2, show_info=lambda *_: None)
        yield audio


class Fake:
    """Beeps, for tests and for Windows."""
    interleave = True
    gain = 1.0
    sr = 24_000

    def __init__(self, a):
        pass

    def stream(self, text):
        if text == "boom":
            raise RuntimeError
        for _ in range(3):
            yield 0.3 * np.sin(np.arange(self.sr // 5) * 2 * np.pi * 440 / self.sr)


def pcm_chunks(engine, text):
    """PCM16 pieces, without the ~0.4 s of silence the models put in front."""
    started = False
    for audio in engine.stream(text):
        audio = np.asarray(audio, dtype=np.float32).reshape(-1) * engine.gain
        if not started:
            loud = np.flatnonzero(np.abs(audio) > 0.01)
            if not len(loud):
                yield b""                         # still a turn, so others are not held up
                continue
            audio, started = audio[max(0, loud[0] - engine.sr // 20):], True
        yield (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("engine", choices=["zonos", "qwen", "f5", "fake"])
    ap.add_argument("--model", default="")
    ap.add_argument("--ref-audio", default="")
    ap.add_argument("--ref-text", default="")
    a = ap.parse_args()
    engine = {"zonos": Zonos, "qwen": Qwen, "f5": F5, "fake": Fake}[a.engine](a)
    for _ in engine.stream("今天天气很好。" if a.engine == "qwen" else "สวัสดีค่ะ"):
        pass                                      # warm up
    inbox: queue.Queue = queue.Queue()

    def read():
        for line in sys.stdin.buffer:
            inbox.put(json.loads(line))
        os._exit(0)                               # the server is gone

    threading.Thread(target=read, daemon=True).start()
    send({"ready": True, "sr": engine.sr})
    active: list[tuple] = []                      # (id, generator), front runs next
    while True:
        while not active or not inbox.empty():
            m = inbox.get()
            if "cancel" in m:
                active = [x for x in active if x[0] != m["cancel"]]
            else:
                active.append((m["id"], pcm_chunks(engine, m["text"])))
        rid, gen = active.pop(0)
        try:
            data = next(gen)
        except StopIteration:
            send({"id": rid, "done": True})
            continue
        except Exception as e:
            send({"id": rid, "error": type(e).__name__})
            continue
        if data:
            send({"id": rid}, data)
        active.insert(len(active) if engine.interleave else 0, (rid, gen))


if __name__ == "__main__":
    main()
