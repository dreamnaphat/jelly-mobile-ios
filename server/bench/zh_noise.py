"""Noisy copies of the Chinese clips: five Mandarin talkers at 10 and 5 dB SNR -> data/real/wav10/, wav5/

    .venv/bin/python bench/zh_noise.py
"""
import json
from pathlib import Path
import numpy as np, soundfile as sf
D = Path(__file__).resolve().parent / "data/real"
C = [json.loads(l) for l in open(D / "zh_clips.jsonl")]
rd = lambda c: sf.read(D / f"wav/{c['id']}.wav", dtype="float32")[0]
pool = [rd(c) for c in C if c["set"] == "mandarin"]
rng = np.random.default_rng(5)
def babble(n): return sum(np.resize(pool[k] / (np.std(pool[k]) + 1e-6), n) for k in rng.choice(len(pool), 5, replace=False))
for c in (c for c in C if c["set"] != "mandarin"):
    a = rd(c); b = babble(len(a)); b = b / np.std(b) * np.std(a)
    for d in (10, 5):
        y = a + b * 10 ** (-d / 20)
        sf.write(D / f"wav{d}/{c['id']}.wav", y / max(1, abs(y).max()), 16000, subtype="PCM_16")
(D / "nospeech").mkdir(exist_ok=True); n = 16000 * 4               # nobody is talking to the phone
sf.write(D / "nospeech/silence.wav", np.zeros(n, "float32"), 16000)
for i in range(4): sf.write(D / f"nospeech/hiss{i}.wav", rng.normal(0, 10 ** (-(20 + 10 * i) / 20), n).astype("float32"), 16000)
for i in range(6): b = babble(n); sf.write(D / f"nospeech/babble{i}.wav", b / np.std(b) * 0.05, 16000, subtype="PCM_16")
