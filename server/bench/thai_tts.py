"""Thai voice shoot-out: F5/JaiTTS (current) vs ZONOS3-Mini vs VoxCPM2, one engine per run.

Per sentence: time to first audio, time to the whole sentence, audio length.
Bursts: N requests arrive together at t=0; time until each one's first audio.
  f5 / vox  one worker, one at a time (neither streams here)
  zonos     both one at a time and interleaved (round-robin over open streams)

"First audio" is when a chunk is ready to send; the network is not included.
All engines clone the same reference clip, which stays outside the repo.

    .venv-newtts/bin/python bench/thai_tts.py --engine zonos|zonos03|zonos40|zonos48|vox|vox6|f5
    # zonos40/48: speaking rate in UTF-8 bytes/s (Thai is 3 bytes a letter, so speed= misfires), temp 0.3
    .venv/bin/python bench/thai_tts.py --score        # Qwen3-ASR reads every clip back
"""
from __future__ import annotations

import argparse, json, statistics as st, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS, OUT = HERE / "results", HERE / "results/tts_out/thai"
JELLY = Path("/Users/dream2/projects/jelly")                     # read-only
REF_AUDIO = JELLY / "recordings/voice_ref/th_female_c009_eq_trim.wav"
REF_TEXT = "เมื่อฉันรักใครสักคนอย่างอ่อนโยนและมันดูสดใส"
MODELS = HERE.parent / "models"
CASES = [json.loads(l) for l in (HERE / "data/thai_tts_cases.jsonl").read_text().splitlines() if l]


class Zonos:
    def __init__(self, **kw):
        from mlx_audio.tts import load
        self.kw = kw
        self.m = load(str(MODELS / "ZONOS3-Mini"))
        self.emb = self.m.extract_speaker_embedding(str(REF_AUDIO))
        self.sr = self.m.sample_rate

    def stream(self, text, seed):
        import numpy as np
        for r in self.m.generate(text=text, lang_code="th", speaker_embedding=self.emb, seed=seed,
                                 stream=True, streaming_interval=0.3, **self.kw):
            yield np.array(r.audio).reshape(-1)


class Vox:
    def __init__(self, steps):
        from mlx_audio.tts import load
        self.m, self.steps = load(str(MODELS / "VoxCPM2-8bit")), steps
        self.sr = self.m.sample_rate

    def stream(self, text, seed):
        import mlx.core as mx, numpy as np
        mx.random.seed(seed)
        for r in self.m.generate(text=text, ref_audio=str(REF_AUDIO), inference_timesteps=self.steps):
            yield np.array(r.audio).reshape(-1)


class F5:
    sr = 24000

    def __init__(self):
        ck = JELLY / "models/jaitts-f5tts"
        self.p = subprocess.Popen(
            [str(HERE.parent / ".venv-tts/bin/python"), str(HERE / "f5_worker.py"), "--ckpt", str(ck / "model.pt"),
             "--vocab", str(ck / "vocab.txt"), "--ref-audio", str(REF_AUDIO), "--ref-text", REF_TEXT,
             "--log", str(RESULTS / "f5_worker.log")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True)
        assert json.loads(self.p.stdout.readline())["ready"]

    def stream(self, text, seed):
        import soundfile as sf
        tmp = OUT / "_f5.wav"
        self.p.stdin.write(json.dumps({"id": "x", "text": text, "out_path": str(tmp)}) + "\n"); self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        assert r["ok"], r
        yield sf.read(tmp, dtype="float32")[0]


def burst(e, n, interleave):
    t0, first, done = time.perf_counter(), {}, {}
    gens = [(i, e.stream(CASES[i % len(CASES)]["text"], 100 + i)) for i in range(n)]
    while gens:
        i, g = gens.pop(0)
        for _ in g:
            first.setdefault(i, time.perf_counter() - t0)
            if interleave:
                gens.append((i, g)); break
        else:
            done[i] = time.perf_counter() - t0
    v = sorted(first.values())
    return {"n": n, "interleave": interleave, "first_p50": st.median(v), "first_max": v[-1], "all_done": max(done.values())}


def run(name, rounds):
    import numpy as np, soundfile as sf
    OUT.mkdir(parents=True, exist_ok=True)
    e = {"zonos": Zonos, "zonos03": lambda: Zonos(temperature=0.3), **{f"zonos{r}": (lambda r=r: Zonos(temperature=0.3, condition_values={"speaking_rate": r})) for r in (40, 48)},
         "vox": lambda: Vox(10), "vox6": lambda: Vox(6), "f5": F5}[name]()
    for _ in range(2):
        list(e.stream("สวัสดีค่ะ วันนี้เป็นอย่างไรบ้างคะ", 1))
    rows = []
    for r in range(rounds):
        for c in CASES:
            t, first, parts = time.perf_counter(), None, []
            gaps, played_until = 0.0, None
            for a in e.stream(c["text"], 1234 + r):
                now = time.perf_counter() - t
                if first is None:
                    first = played_until = now
                gaps += max(0.0, now - played_until)              # playback would have run dry
                played_until = max(played_until, now) + len(a) / e.sr
                parts.append(a)
            total = time.perf_counter() - t
            wav = np.concatenate(parts)
            sf.write(OUT / f"{c['id']}-{name}-r{r}.wav", wav, e.sr)
            rows.append({"id": c["id"], "round": r, "first_s": first, "total_s": total, "audio_s": len(wav) / e.sr, "underrun_s": gaps,
                         "lead_silence_s": float(np.argmax(np.abs(wav) > 0.02)) / e.sr})
    bursts = [burst(e, n, il) for n in (4, 8) for il in ((False, True) if name.startswith("zonos") else (False,))]
    f = [x["first_s"] for x in rows]
    print(f"{name}: first p50 {st.median(f):.2f} max {max(f):.2f} | total p50 {st.median(x['total_s'] for x in rows):.2f} "
          f"| audio p50 {st.median(x['audio_s'] for x in rows):.1f}s | RTF {sum(x['total_s'] for x in rows)/sum(x['audio_s'] for x in rows):.2f} "
          f"| lead silence p50 {st.median(x['lead_silence_s'] for x in rows):.2f} | underrun max {max(x['underrun_s'] for x in rows):.2f}")
    for b in bursts:
        print("  burst", {k: round(v, 2) if isinstance(v, float) else v for k, v in b.items()})
    (RESULTS / f"thai_tts-{name}.json").write_text(json.dumps({"rows": rows, "bursts": bursts}, ensure_ascii=False, indent=1))


def score():
    sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "src"))
    from pipeline import ASR, cer
    asr, text = ASR(), {c["id"]: c["text"] for c in CASES}
    for f in sorted(RESULTS.glob("thai_tts-*.json")):
        if all("cer" in x for x in json.loads(f.read_text())["rows"]):
            continue
        name, d = f.stem.split("-", 1)[1], json.loads(f.read_text())
        for x in d["rows"]:
            x["heard"] = asr(OUT / f"{x['id']}-{name}-r{x['round']}.wav", "th")[0]
            x["cer"] = cer(text[x["id"]], x["heard"])
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
        print(f"{name}: read-back CER mean {st.mean(x['cer'] for x in d['rows'])*100:.1f}%")
        for x in d["rows"]:
            if x["cer"] > 0.03:
                print(f"   {x['id']} r{x['round']} {x['cer']*100:.0f}% {x['heard']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine"); ap.add_argument("--score", action="store_true"); ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    score() if a.score else run(a.engine, a.rounds)
