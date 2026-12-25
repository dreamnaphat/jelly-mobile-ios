"""Fixed noisy copies of the real Thai clips: five KeSpeech talkers mixed in at 10 and 5 dB SNR.

    .venv/bin/python bench/real_noise.py        -> data/real/wav10/, data/real/wav5/
"""
import json
from pathlib import Path
import numpy as np, soundfile as sf
D = Path(__file__).resolve().parent / "data/real"
C = [json.loads(l) for l in open(D / "clips.jsonl")]
rd = lambda c: sf.read(D / f"wav/{c['id']}.wav", dtype="float32")[0]
pool = [rd(c) for c in C if c["set"] == "kespeech"]
rng = np.random.default_rng(3)
for d in (10, 5): (D / f"wav{d}").mkdir(exist_ok=True)
for c in (c for c in C if c["set"] == "thai"):
    a = rd(c)
    b = sum(np.resize(pool[k] / (np.std(pool[k]) + 1e-6), len(a)) for k in rng.choice(len(pool), 5, replace=False))
    b = b / np.std(b) * np.std(a)
    for d in (10, 5):
        y = a + b * 10 ** (-d / 20)
        sf.write(D / f"wav{d}/{c['id']}.wav", y / max(1, abs(y).max()), 16000, subtype="PCM_16")
print(len(list((D / "wav5").glob("*.wav"))), "clips per level")
