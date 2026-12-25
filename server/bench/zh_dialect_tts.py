"""Kaifeng clinic sentences read in Henan dialect by VoxCPM2's designed voices (nobody's real voice).

    .venv/bin/python bench/zh_dialect_tts.py speak m|w|o     -> data/real/wav/kfs*.wav
    .venv/bin/python bench/zh_dialect_tts.py hear            both recognizers -> data/real/kf-{qwen,dialect}.json
Add "words" at the end of either command to use data/kaifeng_words.tsv instead (kfw*.wav, kfw-*.json),
or "say" for data/kaifeng_say.tsv, the wording hearing_warnings() asks people to use (kfy).
Synthetic: the voice reads the characters in a Henan accent, which is not a Kaifeng person talking.
"""
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
H = Path(__file__).resolve().parent; D = H / "data/real"
VOICES = {"m": "中年男性，用河南话说，语气自然", "w": "年轻女性，用河南话说，语气自然", "o": "老年女性，用河南话说，语速稍慢"}
if sys.argv[-1] == "words": PRE, OUT, rows = "kfw", "kfw", [(r[1], r[0]) for r in (l.split("\t") for l in (H / "data/kaifeng_words.tsv").read_text().splitlines()) if r[0] != "control"]
elif sys.argv[-1] == "say": PRE, OUT, rows = "kfy", "kfy", [l.split("\t") for l in (H / "data/kaifeng_say.tsv").read_text().splitlines()]
else: PRE, OUT, rows = "kfs", "kf", [l.split("\t") for l in (H / "data/kaifeng_clinic.tsv").read_text().splitlines()]
clips = [{"id": f"{PRE}{i:02d}{v}", "text": t, "words": w.split()} for i, (t, w) in enumerate(rows) for v in VOICES]
if sys.argv[1] == "speak":
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    v = sys.argv[2]; m = load_model(str(H.parent / "models/VoxCPM2-8bit")); mx.random.seed(ord(v))
    for c in clips:
        if c["id"][-1] != v: continue
        r = list(m.generate(c["text"], instruct=VOICES[v])); a = np.concatenate([np.array(x.audio).reshape(-1) for x in r]).astype("float32")
        sr = r[0].sample_rate; k = sr // 16000; assert sr == 16000 * k
        a = np.convolve(a, np.sinc(np.arange(-24, 25) / k) * np.hamming(49) / k, "same")[::k]        # low-pass, then 16 kHz
        sf.write(D / f"wav/{c['id']}.wav", a / max(1, abs(a).max()), 16000, subtype="PCM_16"); print(c["id"], round(len(a) / 16000, 1), end=" ")
else:
    import mlx_audio.stt.models.base  # noqa: F401
    from mlx_audio.stt.utils import load_model
    for name, path in (("qwen", "/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-8bit"), ("dialect", str(H.parent / "models/cn-multidialect-asr-mlx-8bit"))):
        m = load_model(path)
        out = [{"id": c["id"], "ref": c["text"], "words": c["words"], "hyp": m.generate(str(D / f"wav/{c['id']}.wav"), language="Chinese", max_tokens=200, verbose=False).text.strip()} for c in clips]
        json.dump(out, open(D / f"{OUT}-{name}.json", "w"), ensure_ascii=False)
        print(name); print("\n".join(f"  {r['id']} {r['ref']} | {r['hyp']}" for r in out[:24]))
