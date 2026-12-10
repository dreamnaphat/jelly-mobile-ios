"""Phase 0 — how long does each of N simultaneous MT requests take?

The Mac has one GPU, so N people pressing "talk" at the same moment do not get
N parallel translations. This measures what they DO get, two ways:

  serial  FIFO queue, one request at a time with stream_generate — what Jelly
          does today. Request k waits for the k-1 ahead of it.
  batch   all N decoded together with mlx-lm's BatchGenerator (continuous
          batching). Every request finishes later than it would alone, but the
          last one finishes much sooner than at the back of a queue.

For each N in --levels, a burst of N requests arrives at t=0 and we record, per
request, time to first token and time to the full translation (both measured
from the burst start, so they include waiting). Requests are drawn round-robin
from the 15 Jelly eval sentences (9 Thai<->Mandarin, 6 Kaifeng->Mandarin), and
each output is also scored with the eval's must/must_not rules, so we see
whether batching changes the translations, not just the speed.

Run (one model per process, never two MT models loaded at once):
    uv run python bench/mt_queue.py --model qwen3.6-35b-a3b-4bit
    uv run python bench/mt_queue.py --model qwen3.5-9b-8bit
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import statistics
import sys
import time
from pathlib import Path

import mlx.core as mx
from mlx_lm import load
from mlx_lm.generate import BatchGenerator, stream_generate
from mlx_lm.sample_utils import make_sampler

from jelly_mobile import sysinfo
from jelly_mobile.mt_prompts import has_wrong_script, normalize_messages, translate_messages

HERE = Path(__file__).resolve().parent
JELLY_MODELS = Path("/Users/dream2/projects/jelly/models")      # read-only
MAX_TOKENS = 256


# ---------------------------------------------------------------- requests ---

def load_pool() -> list[dict]:
    """15 requests, interleaved so every burst mixes directions."""
    mt = [json.loads(l) for l in (HERE / "data/mt_cases.jsonl").read_text().splitlines() if l.strip()]
    kf = [json.loads(l) for l in (HERE / "data/kaifeng_cases.jsonl").read_text().splitlines() if l.strip()]
    for i, c in enumerate(kf, 1):
        c["id"] = f"kf{i:02d}"
        c["src"], c["tgt"] = "kf", "zh"
    zh = [c for c in mt if c["src"] == "zh"]
    th = [c for c in mt if c["src"] == "th"]
    pool: list[dict] = []
    while zh or th or kf:
        for bucket in (zh, th, kf):
            if bucket:
                pool.append(bucket.pop(0))
    return pool


def messages_for(case: dict) -> list[dict]:
    if case["src"] == "kf":
        return normalize_messages(case["text"], "kaifeng")
    return translate_messages(case["text"], case["src"], case["tgt"])


def score(case: dict, out: str) -> bool:
    ok = all(m in out for m in case.get("must", []))
    ok = ok and not any(m in out for m in case.get("must_not", []))
    if case["src"] != "kf":
        ok = ok and not has_wrong_script(out, case["tgt"])
    return ok


# ---------------------------------------------------------------- runners ----

class Runner:
    def __init__(self, model_path: Path):
        self.model, self.tok = load(str(model_path))
        self.sampler = make_sampler(temp=0.0)
        self.eos = set(self.tok.eos_token_ids)

    def tokens(self, case: dict) -> list[int]:
        prompt = self.tok.apply_chat_template(messages_for(case), add_generation_prompt=True,
                                              tokenize=False, enable_thinking=False)
        return self.tok.encode(prompt, add_special_tokens=False)

    def serial(self, burst: list[list[int]]) -> list[dict]:
        """FIFO: request k starts only when request k-1 has finished."""
        t0 = time.perf_counter()
        res = []
        for toks in burst:
            first, out, n = None, [], 0
            for r in stream_generate(self.model, self.tok, toks, max_tokens=MAX_TOKENS,
                                     sampler=self.sampler):
                if first is None:
                    first = time.perf_counter()
                out.append(r.text)
                n = r.generation_tokens
            done = time.perf_counter()
            res.append({"ttft": first - t0, "total": done - t0, "gen_tokens": n,
                        "text": "".join(out).strip()})
        return res

    def batch(self, burst: list[list[int]]) -> list[dict]:
        """All N inserted at t=0 and decoded together."""
        t0 = time.perf_counter()
        gen = BatchGenerator(self.model, max_tokens=MAX_TOKENS, sampler=self.sampler,
                             stop_tokens=[[t] for t in self.eos],
                             prefill_batch_size=max(8, len(burst)),
                             completion_batch_size=max(32, len(burst)))
        uids = gen.insert(burst, [MAX_TOKENS] * len(burst))
        first: dict[int, float] = {}
        done: dict[int, float] = {}
        toks: dict[int, list[int]] = {u: [] for u in uids}
        try:
            while responses := gen.next_generated():
                now = time.perf_counter()
                for r in responses:
                    first.setdefault(r.uid, now)
                    if r.finish_reason != "stop":
                        toks[r.uid].append(r.token)
                    if r.finish_reason is not None:
                        done[r.uid] = now
        finally:
            gen.close()
        return [{"ttft": first[u] - t0, "total": done[u] - t0, "gen_tokens": len(toks[u]),
                 "text": self.tok.decode(toks[u]).strip()} for u in uids]


# ---------------------------------------------------------------- helpers ----

def pct(xs: list[float], p: float) -> float:
    """Linear-interpolated percentile (numpy's default)."""
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def mem() -> dict:
    st = sysinfo.memory_state()
    return {"wired_gb": round(st.wired_gb, 1), "free_gb": round(st.free_gb, 1),
            "swap_used_gb": round(st.swap_used_gb, 1)}


def model_gb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1024**3


# ---------------------------------------------------------------- main -------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, help="folder name under jelly/models")
    ap.add_argument("--levels", default="1,2,4,8,10")
    ap.add_argument("--min-rounds", type=int, default=3)
    ap.add_argument("--strategies", default="serial,batch")
    ap.add_argument("--force", action="store_true", help="run even if memory looks tight")
    args = ap.parse_args()

    path = JELLY_MODELS / args.model
    need = model_gb(path) * 1.25 + 4          # weights + KV cache for 10 short prompts + slack
    before_load = mem()
    st = sysinfo.memory_state()
    warn = sysinfo.headroom_warning(need, st)
    print(f"[mem] before load: {before_load}  need ~{need:.0f} GB", flush=True)
    if warn:
        print(warn, flush=True)
    # Swap left over from earlier days is only a note; other people's WIRED
    # memory is what makes the numbers wrong, so only that stops the run.
    if st.total_gb - st.wired_gb < need * 1.3 and not args.force:
        print("หยุดก่อน: ความจำไม่พอ ใส่ --force ถ้าจะวัดต่อ (ตัวเลขจะไม่น่าเชื่อถือ)", file=sys.stderr)
        return 2

    # Wire only what this model needs (Jelly: must be set BEFORE loading).
    cap = int(mx.device_info().get("max_recommended_working_set_size", 0))
    want = int(need * 1024**3)
    mx.set_wired_limit(min(want, cap) if cap else want)

    t = time.perf_counter()
    run = Runner(path)
    load_s = time.perf_counter() - t
    after_load = mem()
    print(f"[load] {args.model} in {load_s:.1f}s  mem {after_load}", flush=True)

    pool = load_pool()
    pool_toks = [run.tokens(c) for c in pool]

    # Warm-up, and each sentence's "alone" reference output.
    ref = run.serial(pool_toks)
    run.batch(pool_toks[:4])
    alone = [r["total"] for r in ref]
    print(f"[warm] alone: p50 {pct(alone, 50):.2f}s  max {max(alone):.2f}s  "
          f"quality {sum(score(c, r['text']) for c, r in zip(pool, ref))}/{len(pool)}", flush=True)

    levels = [int(x) for x in args.levels.split(",")]
    strategies = args.strategies.split(",")
    results = []
    for n in levels:
        rounds = max(args.min_rounds, math.ceil(len(pool) / n))
        for strat in strategies:
            m0 = mem()
            mx.reset_peak_memory()
            rows, walls = [], []
            for r in range(rounds):
                idx = [(r * n + i) % len(pool) for i in range(n)]
                t = time.perf_counter()
                out = getattr(run, strat)([pool_toks[i] for i in idx])
                walls.append(time.perf_counter() - t)
                for i, o in zip(idx, out):
                    o.update(id=pool[i]["id"], ok=score(pool[i], o["text"]),
                             same_as_alone=o["text"] == ref[i]["text"])
                    rows.append(o)
            tot = [x["total"] for x in rows]
            ttft = [x["ttft"] for x in rows]
            gen_tok = sum(x["gen_tokens"] for x in rows)
            summary = {
                "n": n, "strategy": strat, "rounds": rounds, "samples": len(rows),
                "total_p50": pct(tot, 50), "total_p95": pct(tot, 95), "total_max": max(tot),
                "ttft_p50": pct(ttft, 50), "ttft_p95": pct(ttft, 95),
                "burst_wall_p50": statistics.median(walls),
                "gen_tok_per_s": gen_tok / sum(walls),
                "quality_ok": sum(x["ok"] for x in rows), "same_as_alone": sum(x["same_as_alone"] for x in rows),
                "peak_mlx_gb": mx.get_peak_memory() / 1024**3,
                "mem_before": m0, "mem_after": mem(), "rows": rows,
            }
            results.append(summary)
            print(f"[N={n:>2} {strat:<6}] total p50 {summary['total_p50']:5.2f}s  p95 {summary['total_p95']:5.2f}s  "
                  f"max {summary['total_max']:5.2f}s | ttft p50 {summary['ttft_p50']:5.2f}s | "
                  f"{summary['gen_tok_per_s']:6.1f} tok/s | ok {summary['quality_ok']}/{len(rows)} "
                  f"same {summary['same_as_alone']}/{len(rows)} | wired {m0['wired_gb']}→{summary['mem_after']['wired_gb']} GB",
                  flush=True)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_path = HERE / "results" / f"mt_queue-{args.model}-{stamp}.json"
    out_path.write_text(json.dumps({
        "model": args.model, "model_gb": model_gb(path), "load_s": load_s,
        "host": platform.node(), "mlx": mx.__version__,
        "mem_before_load": before_load, "mem_after_load": after_load, "mem_end": mem(),
        "alone": [{"id": c["id"], "total": r["total"], "gen_tokens": r["gen_tokens"],
                   "ok": score(c, r["text"]), "text": r["text"]} for c, r in zip(pool, ref)],
        "results": results,
    }, ensure_ascii=False, indent=1))
    print(f"[done] {out_path}  mem {mem()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
