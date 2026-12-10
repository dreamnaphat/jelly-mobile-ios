"""Persistent Thai TTS worker (F5-TTS + JaiTTS checkpoint). Runs ONLY in server/.venv-tts.

Copied from Jelly src/jelly/tts/f5_server.py and changed in two places: every path
and setting comes from argv (no jelly.config import), and the log goes to this
repo. The model loads once, so each request pays only for synthesis.

Protocol, one JSON object per line:
  stdout once:   {"ready": true, "warmup_ms": float}
  stdin:         {"id": str, "text": str, "out_path": str}   |  {"shutdown": true}
  stdout:        {"id": str, "ok": true, "synth_s": float, "duration_s": float}
                 {"id": str, "ok": false, "error": str}

f5_tts / vocos / hydra print to stdout with no way to switch it off, so the real
stdout is duplicated for our JSON before those are imported and fd 1 goes to the log.

Settings that Jelly fixed by ear (do not change without listening again):
ref_text must match ref_audio exactly, nfe 8, speed 1.2 for this reference.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

_ipc = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")


def _send(obj: dict) -> None:
    _ipc.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _ipc.flush()


ap = argparse.ArgumentParser()
ap.add_argument("--ckpt", required=True)
ap.add_argument("--vocab", required=True)
ap.add_argument("--ref-audio", required=True)
ap.add_argument("--ref-text", required=True)
ap.add_argument("--nfe", type=int, default=8)
ap.add_argument("--speed", type=float, default=1.2)
ap.add_argument("--log", required=True)
args = ap.parse_args()

Path(args.log).parent.mkdir(parents=True, exist_ok=True)
_fd = os.open(args.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
os.dup2(_fd, 1)
os.close(_fd)
sys.stdout = os.fdopen(1, "w", buffering=1, encoding="utf-8")

import soundfile as sf  # noqa: E402
from importlib.resources import files  # noqa: E402

from hydra.utils import get_class  # noqa: E402
from omegaconf import OmegaConf  # noqa: E402

from f5_tts.infer.utils_infer import (  # noqa: E402
    infer_process,
    load_model,
    load_vocoder,
    preprocess_ref_audio_text,
)

_MODEL_NAME = "F5TTS_v1_Base"


def _quiet(*_a, **_k) -> None:
    pass


def _load():
    cfg = OmegaConf.load(str(files("f5_tts").joinpath(f"configs/{_MODEL_NAME}.yaml")))
    cls = get_class(f"f5_tts.model.{cfg.model.backbone}")
    voc_name = cfg.model.mel_spec.mel_spec_type
    vocoder = load_vocoder(vocoder_name=voc_name)
    model = load_model(cls, cfg.model.arch, args.ckpt, mel_spec_type=voc_name, vocab_file=args.vocab)
    ref_audio, ref_text = preprocess_ref_audio_text(args.ref_audio, args.ref_text, show_info=_quiet)
    return model, vocoder, voc_name, ref_audio, ref_text


def _synth(state, text: str, out_path: str) -> float:
    model, vocoder, voc_name, ref_audio, ref_text = state
    audio, sr, _ = infer_process(ref_audio, ref_text, text, model, vocoder, mel_spec_type=voc_name,
                                 nfe_step=args.nfe, speed=args.speed, show_info=_quiet)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(out_path, audio, sr)
    return len(audio) / sr


def main() -> int:
    t0 = time.perf_counter()
    state = _load()
    with tempfile.TemporaryDirectory(prefix="jm_f5_warm_") as td:
        _synth(state, "สวัสดีครับ", str(Path(td) / "w.wav"))
    _send({"ready": True, "warmup_ms": (time.perf_counter() - t0) * 1000})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as e:
            _send({"id": None, "ok": False, "error": f"bad json: {e}"})
            continue
        if req.get("shutdown"):
            break
        try:
            t = time.perf_counter()
            dur = _synth(state, req["text"], req["out_path"])
            _send({"id": req.get("id"), "ok": True, "synth_s": time.perf_counter() - t, "duration_s": dur})
        except Exception as e:  # keep serving; report the failure
            _send({"id": req.get("id"), "ok": False, "error": str(e)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
