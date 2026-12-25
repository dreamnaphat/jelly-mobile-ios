"""Qwen3-ASR on real human speech, with and without context in the system prompt.

    .venv/bin/python bench/real_asr.py 8bit|bf16 base|topic|terms
"""
import json, re, sys, time
from pathlib import Path
H = Path(__file__).resolve().parent; D = H / "data/real"
G = json.loads((H.parent / "src/jelly_mobile/clinic_glossary.json").read_text())
TH, ZH = "บทสนทนาระหว่างแพทย์กับคนไข้ในคลินิก", "医生和病人在诊所里的对话，病人说河南开封话。"
DIALECT = "恁 俺 弄啥 啥 得劲 不得劲 中不中 夜儿个 晌午 木有 木法 可 咋 俺娘 恶心 肚子疼 头晕 睡不着"
CONTEXTS = {"base": {}, "topic": {"Thai": TH, "Chinese": ZH},
       "terms": {"Thai": TH + " " + " ".join(G), "Chinese": ZH + " " + DIALECT}}

def norm(t):
    t = re.sub(r"[^\w\u0e00-\u0e7f]", "", t).replace("_", "").lower()
    if re.search("[\u0e00-\u0e7f]", t):
        return re.sub(r"(.{2,}?)\1", r"\1", t.replace("ๆ", "").replace("ํา", "ำ"))
    return t.replace("儿", "")
def dist(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        c = [i]
        for j, y in enumerate(b, 1): c.append(min(p[j] + 1, c[-1] + 1, p[j - 1] + (x != y)))
        p = c
    return p[-1]

if __name__ == "__main__":
    import mlx_audio.stt.models.base  # noqa: F401
    from mlx_audio.stt.utils import load_model
    quant, ctx = sys.argv[1:3]
    CTX = CONTEXTS[ctx]
    m = load_model(f"/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-{quant}")
    clips = [json.loads(l) for l in open(D / "clips.jsonl")]
    clips += [{"id": c["id"], "set": "synthetic-kf", "text": c["text"], "path": str(H / f"data/audio/{c['id']}.wav")}
              for c in map(json.loads, open(H / "data/pipeline_cases.jsonl")) if c["id"].startswith("kf")]
    out = []
    for c in clips:
        lang = "Thai" if c["set"] == "thai" else "Chinese"
        t = time.perf_counter()
        h = m.generate(c.get("path") or str(D / f"wav/{c['id']}.wav"), language=lang, max_tokens=300, verbose=False,
                       **({"system_prompt": CTX[lang]} if lang in CTX else {})).text.strip()
        a, b = norm(c["text"]), norm(h)
        out.append({"id": c["id"], "set": c["set"], "ref": c["text"], "hyp": h, "err": dist(a, b), "n": len(a), "s": time.perf_counter() - t,
                    "digits": bool(re.search(r"\d", b)) and not re.search(r"\d", a)})
    json.dump(out, open(D / f"asr-{quant}-{ctx}.json", "w"), ensure_ascii=False)
    for s in dict.fromkeys(c["set"] for c in clips):
        x = [r for r in out if r["set"] == s and not r["digits"]]
        print(f"{quant:5} {ctx:6} {s:13} n={len(x):3} CER {100 * sum(r['err'] for r in x) / sum(r['n'] for r in x):5.1f}%  exact {sum(r['err'] == 0 for r in x):3}  p50 {sorted(r['s'] for r in x)[len(x) // 2]:.2f}s")
