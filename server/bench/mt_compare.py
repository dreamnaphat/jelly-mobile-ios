"""Same sentences through several translator set-ups. One model per run.

    .venv-mt/bin/python bench/mt_compare.py qwen|qwen-clinic|hy|hy-clinic

Sets: clinic_cases (seen=true were known failures/passes before the new prompts were
written; the rest are held out), dialect_paths (Kaifeng/Cantonese to Mandarin), mt_cases (Jelly).
Keyword checks only flag; read the output before believing a pass or a fail.
"""
import json, statistics as st, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from mlx_lm import load, stream_generate                              # noqa: E402
from mlx_lm.sample_utils import make_sampler                          # noqa: E402
from jelly_mobile.mt_prompts import CLINIC, normalize_messages, translate_messages  # noqa: E402

JELLY = Path("/Users/dream2/projects/jelly/models")
setup = sys.argv[1]
HY = setup.startswith("hy")
HY_BG = "医生和病人在诊所里的对话。原文来自语音识别，没有标点，请根据词语判断是否为疑问句。"
ZH_NAME = {"th": "泰语", "zh": "普通话"}


def messages(c):
    kind = c.get("dialect")
    if not HY:
        if kind:
            return normalize_messages(c["text"], kind)
        m = translate_messages(c["text"], c["src"], c["tgt"])
        if setup == "qwen-clinic" and c["set"] == "clinic":
            m[0]["content"] += CLINIC
        return m
    tgt = ZH_NAME[c["tgt"]]
    if kind or (setup == "hy-clinic" and c["set"] == "clinic"):
        bg = {"kaifeng": "原文是河南开封方言。", "cantonese": "原文是粤语。"}[kind] if kind else HY_BG
        return [{"role": "user", "content": f"【背景信息】\n{bg}\n\n请结合背景信息将以下文本翻译为{tgt}，"
                 f"注意只需要输出翻译后的结果，不要额外解释。\n\n【待翻译文本】\n{c['text']}"}]
    return [{"role": "user", "content": f"将以下文本翻译为{tgt}，注意只需要输出翻译后的结果，不要额外解释：\n\n{c['text']}"}]


def cases():
    read = lambda f: [json.loads(x) for x in (HERE / "data" / f).read_text().splitlines() if x]
    for c in read("clinic_cases.jsonl"):
        yield {**c, "set": "clinic"}
    for c in read("dialect_paths.jsonl"):
        yield {"id": c["id"], "set": "dialect", "dialect": c["dialect"], "text": c["text"], "tgt": "zh", **c["zh"]}
    for c in read("mt_cases.jsonl"):
        yield {**c, "set": "jelly", "must_any": [[w] for w in c.get("must", [])]}


path = HERE.parent / "models/Hy-MT3-30B-A3B-4bit" if HY else JELLY / "qwen3.6-35b-a3b-4bit"
# hy_v3.py beside the weights was read before use: model definition only, no file or network access
model, tok = load(str(path), **({"trust_remote_code": True} if HY else {}))


def translate(c):
    p = tok.apply_chat_template(messages(c), add_generation_prompt=True, tokenize=False, **({} if HY else {"enable_thinking": False}))
    t, out = time.perf_counter(), ""
    for r in stream_generate(model, tok, tok.encode(p, add_special_tokens=False), max_tokens=300, sampler=make_sampler(temp=0.0)):
        out += r.text
    return out.strip(), time.perf_counter() - t


rows = []
for i, c in enumerate(cases()):
    if i == 0:
        translate(c), translate(c)
    out, s = translate(c)
    ok = all(any(w in out for w in g) for g in c.get("must_any", [])) and not any(w in out for w in c.get("must_not", []))
    rows.append({"id": c["id"], "set": c["set"], "seen": c.get("seen"), "dir": c.get("dialect") or c["src"] + "2" + c["tgt"], "text": c["text"], "out": out, "ok": ok, "s": round(s, 3)})
for name, f in (("clinic th>zh seen", lambda r: r["seen"]), ("clinic th>zh held out", lambda r: r["dir"] == "th2zh" and r["set"] == "clinic" and not r["seen"]),
                ("clinic zh>th", lambda r: r["dir"] == "zh2th" and r["set"] == "clinic"), ("kaifeng>zh", lambda r: r["dir"] == "kaifeng"),
                ("cantonese>zh", lambda r: r["dir"] == "cantonese"), ("jelly", lambda r: r["set"] == "jelly")):
    x = [r for r in rows if f(r)]
    print(f"{setup:12} {name:22} {sum(r['ok'] for r in x)}/{len(x)}  p50 {st.median(r['s'] for r in x):.2f}s")
(HERE / f"results/mt_compare-{setup}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
