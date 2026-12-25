"""Thai recognizers on the same real clips, clean and noisy.

    .venv/bin/python     bench/real_thai_models.py qwen
    .venv-asr/bin/python bench/real_thai_models.py lomasub|typhoon|typhoon-terms [n]     (n = first n clean clips, for timing)
"""
import json, sys, time
import soundfile as sf
from real_asr import CONTEXTS, D, G, H, dist, norm
name, limit = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 0
M = H.parent / "models"
if name == "qwen":                               # what the server runs now
    import mlx_audio.stt.models.base  # noqa: F401
    from mlx_audio.stt.utils import load_model
    m = load_model("/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-8bit")
    run = lambda p: m.generate(str(p), language="Thai", max_tokens=300, verbose=False, system_prompt=CONTEXTS["topic"]["Thai"]).text
elif name == "lomasub":
    import torch
    from transformers import pipeline
    asr = pipeline("automatic-speech-recognition", model=str(M / "lomasub-open"), device="mps", dtype=torch.float32)
    run = lambda p: asr(sf.read(p, dtype="float32")[0], generate_kwargs={"language": "th", "task": "transcribe"})["text"]
else:
    import torch
    from transformers import AutoModelForMultimodalLM, AutoProcessor
    mid = str(M / "typhoon-asr-qwen-1.7b-ctx")
    proc = AutoProcessor.from_pretrained(mid); m = AutoModelForMultimodalLM.from_pretrained(mid, dtype=torch.bfloat16, device_map="mps").eval()
    # its card: a space-joined list of at most ~50 terms, then "Thai" on its own line
    system = " ".join(list(G)[:50]) + "\nThai" if name.endswith("terms") else "Thai"
    def run(p):
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]}, {"role": "user", "content": [{"type": "audio", "audio": sf.read(p, dtype="float32")[0]}]}]
        x = proc.apply_chat_template([msgs], tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt").to(m.device)
        x = {k: v.to(torch.bfloat16) if v.is_floating_point() else v for k, v in x.items()}
        with torch.no_grad(): o = m.generate(**x, max_new_tokens=200)
        return proc.decode(o[:, x["input_ids"].shape[1]:], return_format="transcription_only")[0]
C = [c for c in map(json.loads, open(D / "clips.jsonl")) if c["set"] == "thai"]
run(D / f"wav/{C[0]['id']}.wav"); out = {}
for lv in ("wav",) if limit else ("wav", "wav10", "wav5"):
    R = []
    for c in C[:limit or None]:
        t = time.perf_counter(); h = run(D / lv / f"{c['id']}.wav").strip()
        R.append({"id": c["id"], "ref": c["text"], "hyp": h, "err": dist(norm(c["text"]), norm(h)), "n": len(norm(c["text"])), "s": time.perf_counter() - t})
    out[lv] = R
    print(f"{name:14} {lv:6} CER {100 * sum(r['err'] for r in R) / sum(r['n'] for r in R):5.1f}%  exact {sum(r['err'] == 0 for r in R):3}/{len(R)}  p50 {sorted(r['s'] for r in R)[len(R) // 2]:.2f}s", flush=True)
if not limit: json.dump(out, open(D / f"thai-{name}.json", "w"), ensure_ascii=False)
