"""Chinese recognizers on the same real clips (zh_prepare.py, zh_noise.py). Transcribes only; zh_score.py scores.

    .venv/bin/python bench/zh_models.py qwen|dialect 8bit|bf16 wav,wav10,wav5
"""
import json, sys, time
from pathlib import Path
import mlx_audio.stt.models.base  # noqa: F401
from mlx_audio.stt.utils import load_model
H = Path(__file__).resolve().parent; D = H / "data/real"
name, quant, levels = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
m = load_model({"qwen": f"/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-{quant}",
                "dialect": str(H.parent / f"models/cn-multidialect-asr-mlx-{quant}")}[name])
run = lambda p, lang: m.generate(str(p), language=lang, max_tokens=300, verbose=False).text.strip()
C = [json.loads(l) for l in open(D / "zh_clips.jsonl")]
run(D / f"wav/{C[0]['id']}.wav", "Chinese"); out = []
for lv in levels:
    for c in C:
        if not (D / lv / f"{c['id']}.wav").exists(): continue
        for lang in ["Chinese"] + ["Cantonese"] * c["set"].startswith("yue"):
            t = time.perf_counter(); h = run(D / lv / f"{c['id']}.wav", lang)
            out.append({"id": c["id"], "set": c["set"], "level": lv, "lang": lang, "ref": c["text"], "hyp": h, "s": round(time.perf_counter() - t, 3)})
if "wav" in levels:
    for p in sorted((D / "nospeech").glob("*.wav")):
        for lang in ("Chinese", "Cantonese"): out.append({"id": p.stem, "set": "nospeech", "level": "wav", "lang": lang, "ref": "", "hyp": run(p, lang), "s": 0})
json.dump(out, open(D / f"zh-{name}-{quant}-{'_'.join(levels)}.json", "w"), ensure_ascii=False)
print(name, quant, levels, len(out))
