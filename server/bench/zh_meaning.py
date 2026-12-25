"""What each recognizer's text turns into after the server's own translation chain.

    .venv/bin/python bench/zh_meaning.py yue|kaifeng
yue: Common Voice zh-HK questions through B.1. kaifeng: zh_dialect_tts.py clips through A.1 and A.2.1.
"""
import json, re, sys
from pathlib import Path
from mlx_lm import load
from mlx_lm.generate import BatchGenerator
from mlx_lm.sample_utils import make_sampler
from jelly_mobile.modes import MODES, messages_for
D = Path(__file__).resolve().parent / "data/real"; which = sys.argv[1]
model, tok = load("/Users/dream2/projects/jelly/models/qwen3.6-35b-a3b-4bit")

def ask(batch):
    gen = BatchGenerator(model, max_tokens=300, sampler=make_sampler(temp=0.0), stop_tokens=[[t] for t in set(tok.eos_token_ids)], completion_batch_size=16)
    ids = gen.insert([tok.encode(tok.apply_chat_template(m, add_generation_prompt=True, tokenize=False, enable_thinking=False), add_special_tokens=False) for m in batch], [300] * len(batch))
    out = {i: [] for i in ids}; left = set(ids)
    while left:
        for r in gen.next()[1]:
            if r.finish_reason != "stop": out[r.uid].append(r.token)
            if r.finish_reason: left.discard(r.uid)
    gen.close(); return [tok.decode(out[i]).strip() for i in ids]

ASK = re.compile("邊個會知道|有無人知道|有冇人知道|嗎|係咪|點樣|點解|幾多|邊度|未呀|乜嘢|好唔好|[?？]")
if which == "yue":
    R = {n: {r["id"]: r for r in json.load(open(D / f"zh-{n}-8bit-wav.json")) if r["set"] == "yue-hongkong" and r["lang"] == "Cantonese"} for n in ("qwen", "dialect")}
    ids, modes = [i for i, r in R["qwen"].items() if ASK.search(r["ref"])], ["B.1"]
else:
    R = {n: {r["id"]: r for r in json.load(open(D / f"kf-{n}.json"))} for n in ("qwen", "dialect")}
    ids, modes = list(R["qwen"]), ["A.1", "A.2.1"]
jobs = {(i, n): (R["qwen"][i]["ref"] if n == "ref" else R[n][i]["hyp"]) for i in ids for n in ("ref", "qwen", "dialect")}
uniq = sorted(set(jobs.values())); done = {}
for mode in modes:
    cur = uniq
    for step in MODES[mode].steps:
        new = []
        for k in range(0, len(cur), 48): new += ask([messages_for(step, t) for t in cur[k:k + 48]])
        cur = new
    done[mode] = dict(zip(uniq, cur))
out = [{"id": i, "text": {n: jobs[i, n] for n in ("ref", "qwen", "dialect")}, **{m: {n: done[m][jobs[i, n]] for n in ("ref", "qwen", "dialect")} for m in modes}} for i in ids]
json.dump(out, open(D / f"meaning-{which}.json", "w"), ensure_ascii=False, indent=1)
print(len(ids), "clips")
if which == "yue":
    for n in ("ref", "qwen", "dialect"): print(n, "heard with ?", sum(bool(re.search("[?？]", r["text"][n])) for r in out), " Mandarin with ?", sum(bool(re.search("[?？]", r["B.1"][n])) for r in out))
    for r in out:
        if "？" in r["B.1"]["qwen"] and "？" not in r["B.1"]["dialect"]: print(r["text"]["ref"], "|", r["text"]["dialect"], "->", r["B.1"]["dialect"], "| qwen ->", r["B.1"]["qwen"])
