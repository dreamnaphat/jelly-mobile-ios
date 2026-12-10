"""Mac-side time for each A/B mode, from "all audio has arrived" to "first audio ready".

For each test sentence (macOS `say` audio at 16 kHz, bench/data/pipeline_cases.jsonl)
it runs the chain the server would run once the phone has sent the audio:

  ASR (Qwen3-ASR-1.7B 8-bit) -> normalize and/or translate (MT, temp 0)
  -> first audio (Mandarin: Qwen3-TTS-0.6B voice clone, streamed;
                  Thai: F5 + JaiTTS, whole sentence at once)

  A.1    Kaifeng   -> ASR Chinese   -> normalize(kaifeng)              -> Mandarin voice
  A.2.1  Kaifeng   -> ASR Chinese   -> normalize -> translate zh->th   -> Thai voice
  A.2.2  Thai      -> ASR Thai      -> translate th->zh                -> Mandarin voice
  B.1    Cantonese -> ASR Cantonese -> normalize(cantonese)            -> Mandarin voice
  B.2.1  Mandarin  -> ASR Chinese   -> translate zh->th                -> Thai voice  (= B.3.2 per segment)
  B.2.2  Thai      -> ASR Thai      -> translate th->zh                -> Mandarin voice (= B.3.1 per segment)

One request at a time, nothing queued, so these are the floor. Network time is
measured separately by netbench. MT is the 35B-A3B by default, standing in for
both "27B" and "14B" until those are on disk.

Caveats: the audio is synthetic. The "Kaifeng" clips are Kaifeng sentences read by
the standard Mandarin voice (macOS has no Kaifeng voice), so they test the text
path and timing, not how well ASR hears a real Kaifeng accent.

Uses models and two voice reference clips from /Users/dream2/projects/jelly read-only.
Thai TTS runs in server/.venv-tts (torch), created from server/tts-requirements.txt.

    ~/.local/bin/uv run python bench/pipeline.py [--rounds 3] [--mt qwen3.6-35b-a3b-4bit]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

import mlx.core as mx
import numpy as np
import soundfile as sf

import mlx_audio.stt.models.base  # noqa: F401  (import first: breaks mlx_audio.stt's circular import)
from mlx_audio.stt.utils import load_model as load_stt
from mlx_audio.tts.utils import load_model as load_tts
from mlx_lm.generate import stream_generate

from jelly_mobile import sysinfo
from jelly_mobile.mt_prompts import has_wrong_script, normalize_messages, translate_messages
from mt_queue import JELLY_MODELS, Runner, mem, model_gb

HERE = Path(__file__).resolve().parent
JELLY = Path("/Users/dream2/projects/jelly")                     # read-only
RESULTS = HERE / "results"
TTS_OUT = RESULTS / "tts_out"
TTS_PY = HERE.parent / ".venv-tts" / "bin" / "python"

ASR_MODEL = JELLY_MODELS / "qwen3-asr-1.7b-8bit"                  # Jelly: 8-bit, never 4-bit
ZH_TTS_MODEL = JELLY_MODELS / "qwen3-tts-0.6b-base-4bit"
ZH_REF_AUDIO = JELLY / "eval/smoke/ref_zh.wav"
ZH_REF_TEXT = "各位弟兄姐妹，欢迎大家来到今天的聚会，希望大家都能明白今天的信息。"
ZH_SEED, ZH_TEMP, ZH_STREAM_INTERVAL = 1234, 0.3, 0.5             # Jelly settings (never temp 0)
TH_CKPT = JELLY_MODELS / "jaitts-f5tts/model.pt"
TH_VOCAB = JELLY_MODELS / "jaitts-f5tts/vocab.txt"
TH_REF_AUDIO = JELLY / "recordings/voice_ref/th_female_c009_eq_trim.wav"
TH_REF_TEXT = "เมื่อฉันรักใครสักคนอย่างอ่อนโยนและมันดูสดใส"
TH_NFE, TH_SPEED = 8, 1.2                                          # Jelly settings, chosen by ear

ASR_LANG = {"th": "Thai", "zh": "Chinese", "kf": "Chinese", "yue": "Cantonese"}
MODES: dict[str, tuple[str, list[tuple], str]] = {
    "A.1":   ("kf",  [("norm", "kaifeng")], "zh"),
    "A.2.1": ("kf",  [("norm", "kaifeng"), ("tr", "zh", "th")], "th"),
    "A.2.2": ("th",  [("tr", "th", "zh")], "zh"),
    "B.1":   ("yue", [("norm", "cantonese")], "zh"),
    "B.2.1": ("zh",  [("tr", "zh", "th")], "th"),
    "B.2.2": ("th",  [("tr", "th", "zh")], "zh"),
}
PUNCT = set(" \t\n，。？！、；：,.?!;:\"'“”‘’（）()…-")


# ---------------------------------------------------------------- stages -----

class ASR:
    def __init__(self) -> None:
        self.m = load_stt(str(ASR_MODEL))

    def __call__(self, wav: Path, lang: str) -> tuple[str, float]:
        t = time.perf_counter()
        out = self.m.generate(str(wav), language=ASR_LANG[lang], max_tokens=256, verbose=False)
        return (getattr(out, "text", "") or "").strip(), time.perf_counter() - t


class MT:
    def __init__(self, path: Path) -> None:
        self.r = Runner(path)

    def __call__(self, messages: list[dict]) -> tuple[str, float]:
        tok = self.r.tok
        prompt = tok.apply_chat_template(messages, add_generation_prompt=True,
                                         tokenize=False, enable_thinking=False)
        ids = tok.encode(prompt, add_special_tokens=False)
        t = time.perf_counter()
        out = [r.text for r in stream_generate(self.r.model, tok, ids, max_tokens=256,
                                               sampler=self.r.sampler)]
        return "".join(out).strip(), time.perf_counter() - t


class ZhTTS:
    """One generate() call per utterance, fixed seed, streamed (Jelly's locked convention)."""

    def __init__(self) -> None:
        self.m = load_tts(str(ZH_TTS_MODEL))
        self.sr = int(getattr(self.m, "sample_rate", 24000))

    def __call__(self, text: str, out_path: Path) -> tuple[float, float, float]:
        mx.random.seed(ZH_SEED)
        t = time.perf_counter()
        first, chunks = None, []
        for seg in self.m.generate(text=text, lang_code="chinese", ref_audio=str(ZH_REF_AUDIO),
                                   ref_text=ZH_REF_TEXT, temperature=ZH_TEMP, stream=True,
                                   streaming_interval=ZH_STREAM_INTERVAL, verbose=False):
            if first is None:
                first = time.perf_counter()
            chunks.append(np.asarray(seg.audio))
        done = time.perf_counter()
        audio = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
        sf.write(str(out_path), audio, self.sr)
        return (first or done) - t, done - t, len(audio) / self.sr


class ThTTS:
    """F5 in its own torch venv, loaded once. Whole sentence, so first audio == done."""

    def __init__(self) -> None:
        if not TTS_PY.exists():
            raise SystemExit(f"ไม่พบ {TTS_PY} สร้างด้วย: uv venv .venv-tts --python 3.12 && "
                             "uv pip install --python .venv-tts/bin/python -r tts-requirements.txt")
        env = dict(os.environ, HF_HUB_OFFLINE="1")
        self.p = subprocess.Popen(
            [str(TTS_PY), str(HERE / "f5_worker.py"), "--ckpt", str(TH_CKPT), "--vocab", str(TH_VOCAB),
             "--ref-audio", str(TH_REF_AUDIO), "--ref-text", TH_REF_TEXT, "--nfe", str(TH_NFE),
             "--speed", str(TH_SPEED), "--log", str(RESULTS / "f5_worker.log")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env,
            stderr=open(RESULTS / "f5_worker.log", "a"))            # tqdm bars and torch warnings
        self.ready: dict | None = None

    def wait_ready(self) -> dict:
        if self.ready is None:
            self.ready = self._read()
        return self.ready

    def _read(self) -> dict:
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("f5_worker หยุดทำงาน ดู bench/results/f5_worker.log")
        return json.loads(line)

    def __call__(self, text: str, out_path: Path) -> tuple[float, float, float]:
        self.wait_ready()
        t = time.perf_counter()
        self.p.stdin.write(json.dumps({"id": "x", "text": text, "out_path": str(out_path)},
                                      ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        r = self._read()
        el = time.perf_counter() - t
        if not r.get("ok"):
            raise RuntimeError(f"Thai TTS failed: {r.get('error')}")
        return el, el, r["duration_s"]

    def close(self) -> None:
        try:
            self.p.stdin.write('{"shutdown": true}\n')
            self.p.stdin.flush()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()


# ---------------------------------------------------------------- helpers ----

def cer(ref: str, hyp: str) -> float:
    a = [c for c in ref if c not in PUNCT]
    b = [c for c in hyp if c not in PUNCT]
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(1, len(a))


def run_once(case: dict, mode: str, c: dict, out_path: Path) -> dict:
    lang, steps, tgt = MODES[mode]
    text, asr_s = c["asr"](HERE / "data/audio" / f"{case['id']}.wav", lang)
    cur, mt_steps = text, []
    for st in steps:
        msgs = normalize_messages(cur, st[1]) if st[0] == "norm" else translate_messages(cur, st[1], st[2])
        cur, s = c["mt"](msgs)
        mt_steps.append({"step": st[0], "s": s, "out": cur})
    first, total, dur = c[tgt](cur, out_path)
    mt_s = sum(m["s"] for m in mt_steps)
    return {"asr": asr_s, "mt": mt_s, "tts_first": first, "tts_total": total, "out_audio_s": dur,
            "text_ready": asr_s + mt_s, "first_audio": asr_s + mt_s + first,
            "mt_tts_only": mt_s + first,
            "transcript": text, "mt_steps": mt_steps, "wrong_script": has_wrong_script(cur, tgt)}


METRICS = ("asr", "mt", "tts_first", "text_ready", "first_audio", "mt_tts_only")


def summarise(rows: list[dict]) -> dict:
    return {k: {"median": statistics.median(r[k] for r in rows), "max": max(r[k] for r in rows)}
            for k in METRICS}


# ---------------------------------------------------------------- main -------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mt", default="qwen3.6-35b-a3b-4bit", help="folder name under jelly/models")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--force", action="store_true", help="run even if memory looks tight")
    args = ap.parse_args()

    RESULTS.mkdir(exist_ok=True)
    TTS_OUT.mkdir(exist_ok=True)
    mt_path = JELLY_MODELS / args.mt
    mlx_gb = model_gb(ASR_MODEL) + model_gb(mt_path) + model_gb(ZH_TTS_MODEL)
    need = mlx_gb * 1.25 + 4 + 4                      # + KV/slack, + F5 under torch
    st = sysinfo.memory_state()
    before = mem()
    print(f"[mem] before load: {before}  need ~{need:.0f} GB", flush=True)
    if st.total_gb - st.wired_gb < need * 1.3 and not args.force:
        print("หยุดก่อน: ความจำไม่พอ ใส่ --force ถ้าจะวัดต่อ (ตัวเลขจะไม่น่าเชื่อถือ)", file=sys.stderr)
        return 2
    cap = int(mx.device_info().get("max_recommended_working_set_size", 0))
    want = int((mlx_gb * 1.25 + 4) * 1024**3)
    mx.set_wired_limit(min(want, cap) if cap else want)

    load = {}
    th = ThTTS()                                               # loads in its own process meanwhile
    t = time.perf_counter(); asr = ASR(); load["asr"] = time.perf_counter() - t
    t = time.perf_counter(); mt = MT(mt_path); load["mt"] = time.perf_counter() - t
    t = time.perf_counter(); zh = ZhTTS(); load["zh_tts"] = time.perf_counter() - t
    load["th_tts_ready_ms"] = th.wait_ready()["warmup_ms"]
    after = mem()
    print(f"[load] {load}  mem {after}", flush=True)
    comps = {"asr": asr, "mt": mt, "zh": zh, "th": th}

    cases = [json.loads(l) for l in (HERE / "data/pipeline_cases.jsonl").read_text().splitlines() if l.strip()]
    modes = [m for m in args.modes.split(",") if m]
    scratch = RESULTS / "tts_out" / "_scratch.wav"
    try:
        for m in modes:                                        # warm-up: every path once
            run_once(next(c for c in cases if c["lang"] == MODES[m][0]), m, comps, scratch)

        out_modes = {}
        for m in modes:
            per_case = []
            for case in (c for c in cases if c["lang"] == MODES[m][0]):
                rounds = [run_once(case, m, comps, TTS_OUT / f"{m}-{case['id']}.wav" if r == 0 else scratch)
                          for r in range(args.rounds)]
                med = {k: statistics.median(r[k] for r in rounds) for k in METRICS}
                first = rounds[0]
                per_case.append({"id": case["id"], "ref": case["text"], **med,
                                 "tts_total": statistics.median(r["tts_total"] for r in rounds),
                                 "out_audio_s": first["out_audio_s"], "transcript": first["transcript"],
                                 "asr_cer": round(cer(case["text"], first["transcript"]), 3),
                                 "mt_steps": [{"step": s["step"], "out": s["out"]} for s in first["mt_steps"]],
                                 "wrong_script": first["wrong_script"]})
                last = per_case[-1]
                print(f"{m:6} {case['id']:6} asr {last['asr']:.2f}  mt {last['mt']:.2f}  "
                      f"tts1 {last['tts_first']:.2f}  => text {last['text_ready']:.2f}  "
                      f"audio {last['first_audio']:.2f}  | {last['transcript']} -> {last['mt_steps'][-1]['out']}",
                      flush=True)
            out_modes[m] = {"summary": summarise(per_case), "cases": per_case}
    finally:
        th.close()

    print("\nmode    n  asr    mt     tts1   text   audio  (median / max, seconds)")
    for m, d in out_modes.items():
        s = d["summary"]
        cell = lambda k: f"{s[k]['median']:.2f}/{s[k]['max']:.2f}"  # noqa: E731
        print(f"{m:6} {len(d['cases']):2}  {cell('asr')}  {cell('mt')}  {cell('tts_first')}  "
              f"{cell('text_ready')}  {cell('first_audio')}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = RESULTS / f"pipeline-{args.mt}-{stamp}.json"
    out.write_text(json.dumps({
        "meta": {"mt": args.mt, "asr": ASR_MODEL.name, "zh_tts": ZH_TTS_MODEL.name, "th_tts": "jaitts-f5tts nfe8",
                 "rounds": args.rounds, "load": load, "mem_before": before, "mem_after": after,
                 "mem_end": mem(), "machine": platform.platform(), "audio": "macOS say 16 kHz"},
        "modes": out_modes}, ensure_ascii=False, indent=1))
    print(f"\n[saved] {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
