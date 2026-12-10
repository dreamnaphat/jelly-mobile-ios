"""Phase 0 — the two directions the 24 Nov spec added, on text (no audio yet).

  A.1    Kaifeng -> Mandarin   normalize (Jelly's measured path)
  A.2.1  Kaifeng -> Thai       NEW. Three ways tried:
           one    translate the dialect transcript straight to Thai (what Jelly's
                  zh2zhth does)
           hint   the same, plus a generic line saying the source is Kaifeng
                  dialect (no word list — that would just copy the test set)
           two    normalize to Mandarin first, then translate Mandarin -> Thai
  B.1    Cantonese -> Mandarin normalize (Jelly 9 Oct: 6/6)

Each case is scored with any-of groups (must_any) and must_not, never exact
text. Latency is the median of 3 warm runs per case, in one process.

    uv run python bench/dialect_paths.py --model qwen3.6-35b-a3b-4bit
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import mlx.core as mx
from mlx_lm.generate import stream_generate

from jelly_mobile import sysinfo
from jelly_mobile.mt_prompts import (LANG_NAME, TRANSLATE_SYSTEM, _glossary_clause, has_wrong_script,
                                     normalize_messages, translate_messages)
from mt_queue import JELLY_MODELS, Runner, mem, model_gb, pct

HERE = Path(__file__).resolve().parent
RUNS = 3

KAIFENG_HINT = (" The source is speech in 开封话 (the Kaifeng dialect of Henan, Zhongyuan Mandarin), "
                "written down in Chinese characters. Interpret dialect words and grammar by their "
                "meaning in that dialect, not by their standard-Mandarin reading.")


def hinted_messages(text: str) -> list[dict]:
    system = TRANSLATE_SYSTEM.format(tgt=LANG_NAME["th"], glossary=_glossary_clause("zh2th")) + KAIFENG_HINT
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


def check(rule: dict, out: str, tgt: str) -> bool:
    if any(w in out for w in rule.get("must_not", [])):
        return False
    if not all(any(a in out for a in group) for group in rule.get("must_any", [])):
        return False
    return not has_wrong_script(out, tgt)


class Gen:
    def __init__(self, run: Runner):
        self.run = run

    def __call__(self, messages: list[dict]) -> tuple[str, float]:
        tok = self.run.tok
        prompt = tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                         enable_thinking=False)
        ids = tok.encode(prompt, add_special_tokens=False)
        t0 = time.perf_counter()
        out = "".join(r.text for r in stream_generate(self.run.model, tok, ids, max_tokens=256,
                                                      sampler=self.run.sampler))
        return out.strip(), time.perf_counter() - t0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen3.6-35b-a3b-4bit")
    args = ap.parse_args()
    path = JELLY_MODELS / args.model
    need = model_gb(path) * 1.25 + 4
    st = sysinfo.memory_state()
    print(f"[mem] before load: {mem()}  need ~{need:.0f} GB", flush=True)
    if st.total_gb - st.wired_gb < need * 1.3:
        print("หยุดก่อน: ความจำไม่พอ", file=sys.stderr)
        return 2
    cap = int(mx.device_info().get("max_recommended_working_set_size", 0))
    mx.set_wired_limit(min(int(need * 1024**3), cap) if cap else int(need * 1024**3))

    run = Runner(path)
    gen = Gen(run)
    cases = [json.loads(l) for l in (HERE / "data/dialect_paths.jsonl").read_text().splitlines() if l.strip()]
    gen(normalize_messages("俺不会弄这。"))          # warm-up
    gen(translate_messages("你好", "zh", "th"))

    def timed(fn):
        outs, secs = [], []
        for _ in range(RUNS):
            o, s = fn()
            outs.append(o)
            secs.append(s)
        return outs[0], statistics.median(secs), len(set(outs)) == 1

    rows = []
    for c in cases:
        if c["dialect"] == "cantonese":
            out, s, stable = timed(lambda: gen(normalize_messages(c["text"], "cantonese")))
            rows.append({"id": c["id"], "path": "B.1 yue→zh", "out": out, "s": s, "stable": stable,
                         "ok": check(c["zh"], out, "zh")})
            continue
        out, s, stable = timed(lambda: gen(normalize_messages(c["text"], "kaifeng")))
        rows.append({"id": c["id"], "path": "A.1 kf→zh", "out": out, "s": s, "stable": stable,
                     "ok": check(c["zh"], out, "zh")})
        zh_out = out
        out, s, stable = timed(lambda: gen(translate_messages(c["text"], "zh", "th")))
        rows.append({"id": c["id"], "path": "A.2.1 kf→th one", "out": out, "s": s, "stable": stable,
                     "ok": check(c["th"], out, "th")})
        out, s, stable = timed(lambda: gen(hinted_messages(c["text"])))
        rows.append({"id": c["id"], "path": "A.2.1 kf→th hint", "out": out, "s": s, "stable": stable,
                     "ok": check(c["th"], out, "th")})

        def two():
            mid, s1 = gen(normalize_messages(c["text"], "kaifeng"))
            fin, s2 = gen(translate_messages(mid, "zh", "th"))
            return f"{fin}  ⟵ {mid}", s1 + s2
        out, s, stable = timed(two)
        rows.append({"id": c["id"], "path": "A.2.1 kf→th two", "out": out, "s": s, "stable": stable,
                     "ok": check(c["th"], out.split("  ⟵ ")[0], "th")})

    print()
    for r in rows:
        print(f"{r['path']:<18} {r['id']:<6} {'ok ' if r['ok'] else 'BAD'} {r['s']:.2f}s  {r['out']}", flush=True)
    print()
    for p in dict.fromkeys(r["path"] for r in rows):
        rs = [r for r in rows if r["path"] == p]
        secs = [r["s"] for r in rs]
        print(f"{p:<18} ok {sum(r['ok'] for r in rs)}/{len(rs)}  p50 {pct(secs, 50):.2f}s  "
              f"max {max(secs):.2f}s  stable {sum(r['stable'] for r in rs)}/{len(rs)}", flush=True)

    out_path = HERE / "results" / f"dialect_paths-{args.model}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_path.write_text(json.dumps({"model": args.model, "mem_end": mem(), "rows": rows},
                                   ensure_ascii=False, indent=1))
    print(f"[done] {out_path}  mem {mem()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
