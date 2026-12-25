"""Does page A know Kaifeng and Henan words? Text only: data/kaifeng_words.tsv -> A.1 and A.2.1.

    .venv/bin/python bench/kaifeng_words.py [out-name]            the sentences as typed
    .venv/bin/python bench/kaifeng_words.py [out-name] heard      what Qwen3-ASR wrote for three synthetic Henan voices
Each runs without the glossary, with exact matches only, and with matches by sound. Columns: dialect word, sentence, what correct Mandarin must contain (any further columns too). Word meanings come from
kaifeng_glossary.json's sources (docs/benchmarks.md section 16); the sentences were written by Claude.
"""
import json, re, sys
from pathlib import Path
from mlx_lm import load
from mlx_lm.generate import BatchGenerator
from mlx_lm.sample_utils import make_sampler
from jelly_mobile.modes import MODES, messages_for
H = Path(__file__).resolve().parent
model, tok = load("/Users/dream2/projects/jelly/models/qwen3.6-35b-a3b-4bit")

def ask(batch):
    gen = BatchGenerator(model, max_tokens=200, sampler=make_sampler(temp=0.0), stop_tokens=[[t] for t in set(tok.eos_token_ids)], completion_batch_size=16)
    ids = gen.insert([tok.encode(tok.apply_chat_template(m, add_generation_prompt=True, tokenize=False, enable_thinking=False), add_special_tokens=False) for m in batch], [200] * len(batch))
    out = {i: [] for i in ids}; left = set(ids)
    while left:
        for r in gen.next()[1]:
            if r.finish_reason != "stop": out[r.uid].append(r.token)
            if r.finish_reason: left.discard(r.uid)
    gen.close(); return [tok.decode(out[i]).strip() for i in ids]

if __name__ == "__main__":
    from jelly_mobile import mt_prompts as P
    rows = [l.split("\t") for l in (H / "data/kaifeng_words.tsv").read_text().splitlines()]; full, by_sound = P.KAIFENG_TERMS, P.misheard_terms
    if "heard" in sys.argv: rows = [[r[0], h["hyp"], *r[2:]] for r, i in zip([r for r in rows if r[0] != "control"], range(999)) for h in json.load(open(H / "data/real/kfw-qwen.json"))[3 * i:3 * i + 3]]
    norm, thai = MODES["A.2.1"].steps; got = {}
    for name, terms, sound in (("none", {}, lambda t: []), ("exact", full, lambda t: []), ("sound", full, by_sound)):
        P.KAIFENG_TERMS, P.misheard_terms = terms, sound
        zh = ask([messages_for(norm, r[1]) for r in rows]); got[name] = [(z, all(re.search(m, z) for m in r[2:])) for r, z in zip(rows, zh)]
        for kind in (False, True):
            x = [k for r, (_, k) in zip(rows, got[name]) if (r[0] == "control") == kind]
            if x: print(name, "plain sentences" if kind else "dialect sentences", "right", sum(x), "/", len(x))
    out = [dict(word=r[0], text=r[1], **{n: got[n][i][0] for n in got}, ok=[got[n][i][1] for n in got]) for i, r in enumerate(rows)]
    if len(sys.argv) > 1: json.dump(out, open(H / f"results/kaifeng_words-{sys.argv[1]}.json", "w"), ensure_ascii=False, indent=1)
    for r in out:
        if not r["ok"][2] or r["ok"][1] != r["ok"][2]: print("OK" if r["ok"][2] else "X ", r["word"], "|", r["text"], "| none:", r["none"], "| exact:", r["exact"], "| sound:", r["sound"])
