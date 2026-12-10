"""Several people at once: the whole A/B chain under bursts of N simultaneous requests.

Each stage is its own worker, so stages overlap the way a real server's would:

  ASR process ........ one request at a time (FIFO)
  MT process ......... continuous batching: a new request joins the batch already decoding
  Mandarin TTS process one request at a time, streamed
  Thai TTS ........... K separate F5 processes sharing one FIFO (K = --th-workers)

All of them share the one GPU. This process (the orchestrator) moves each request to
its next stage and stamps every event on its own clock.

A burst of N requests is fired at t=0, the six modes mixed round-robin (see
pipeline.py for the chains). Per request, measured from t=0:
  text ready  = last MT step finished
  first audio = first chunk of the translated voice is ready to send

Same caveats as pipeline.py: synthetic `say` audio, MT 35B-A3B standing in for 27B/14B,
network not included.

    ~/.local/bin/uv run python bench/concurrency.py [--levels 1,2,4,6,8] [--th-workers 1,2] [--rounds 6]
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import platform
import queue
import random
import statistics
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
MAX_TOKENS = 256

# --scenario all: every session running at the same time (user, 27 Nov 2026).
# (session, modes taken in turn, seconds between button releases; each gap is jittered ±25%)
SESSIONS = [
    ("A.2 clinic", ["A.2.1", "A.2.2"], 6.0),
    ("B.1 cantonese", ["B.1"], 8.0),
    ("B.2 seminar", ["B.2.1", "B.2.2"], 6.0),
    ("B.3.2 sermon", ["B.2.1"], 4.0),     # Mandarin preacher -> Thai voice, a segment every ~4 s
]


def _wire(gb: float) -> None:
    import mlx.core as mx
    cap = int(mx.device_info().get("max_recommended_working_set_size", 0))
    want = int((gb * 1.25 + 2) * 1024**3)
    mx.set_wired_limit(min(want, cap) if cap else want)


# ------------------------------------------------------------ stage workers --

def asr_worker(q_in, q_out) -> None:
    from mt_queue import model_gb
    from pipeline import ASR, ASR_MODEL
    _wire(model_gb(ASR_MODEL))
    asr = ASR()
    q_out.put(("ready", "asr"))
    while (job := q_in.get()) is not None:
        rid, wav, lang = job
        text, _ = asr(Path(wav), lang)
        q_out.put(("asr", rid, text))


def mt_worker(q_in, q_out, mt_name: str) -> None:
    from mlx_lm.generate import BatchGenerator
    from mt_queue import JELLY_MODELS, Runner, model_gb
    path = JELLY_MODELS / mt_name
    _wire(model_gb(path) + 2)
    run = Runner(path)
    gen = BatchGenerator(run.model, max_tokens=MAX_TOKENS, sampler=run.sampler,
                         stop_tokens=[[t] for t in run.eos],
                         prefill_batch_size=8, completion_batch_size=32)

    def tokens(messages):
        p = run.tok.apply_chat_template(messages, add_generation_prompt=True,
                                        tokenize=False, enable_thinking=False)
        return run.tok.encode(p, add_special_tokens=False)

    q_out.put(("ready", "mt"))
    active: dict[int, tuple] = {}
    stop = False
    while not (stop and not active):
        jobs = []
        if not active:
            j = q_in.get()
            if j is None:
                break
            jobs.append(j)
        while True:                                  # everything else already waiting joins now
            try:
                j = q_in.get_nowait()
            except queue.Empty:
                break
            if j is None:
                stop = True
                break
            jobs.append(j)
        if jobs:
            uids = gen.insert([tokens(j[2]) for j in jobs], [MAX_TOKENS] * len(jobs))
            for u, j in zip(uids, jobs):
                active[u] = (j[0], j[1], [])
        _, resps = gen.next()
        for r in resps:
            a = active.get(r.uid)
            if a is None:
                continue
            if r.finish_reason != "stop":
                a[2].append(r.token)
            if r.finish_reason is not None:
                q_out.put(("mt", a[0], a[1], run.tok.decode(a[2]).strip()))
                del active[r.uid]
    gen.close()


def zh_worker(q_in, q_out) -> None:
    import mlx.core as mx
    import numpy as np
    from mlx_audio.tts.utils import load_model as load_tts
    from mt_queue import model_gb
    from pipeline import (ZH_REF_AUDIO, ZH_REF_TEXT, ZH_SEED, ZH_STREAM_INTERVAL, ZH_TEMP,
                          ZH_TTS_MODEL)
    _wire(model_gb(ZH_TTS_MODEL))
    m = load_tts(str(ZH_TTS_MODEL))
    sr = int(getattr(m, "sample_rate", 24000))
    q_out.put(("ready", "zh"))
    while (job := q_in.get()) is not None:
        rid, text = job
        mx.random.seed(ZH_SEED)
        n, first = 0, True
        for seg in m.generate(text=text, lang_code="chinese", ref_audio=str(ZH_REF_AUDIO),
                              ref_text=ZH_REF_TEXT, temperature=ZH_TEMP, stream=True,
                              streaming_interval=ZH_STREAM_INTERVAL, verbose=False):
            if first:
                q_out.put(("tts_first", rid))
                first = False
            n += int(np.asarray(seg.audio).shape[0])
        q_out.put(("tts_done", rid, n / sr))


def th_thread(worker, k: int, q_in: "queue.Queue", q_out) -> None:
    scratch = RESULTS / "tts_out" / f"_th_worker{k}.wav"
    while (job := q_in.get()) is not None:
        rid, text = job
        _, _, dur = worker(text, scratch)            # whole sentence: first audio == done
        q_out.put(("tts_first", rid))
        q_out.put(("tts_done", rid, dur))


# ------------------------------------------------------------ orchestrator ---

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mt", default="qwen3.6-35b-a3b-4bit")
    ap.add_argument("--levels", default="1,2,4,6,8")
    ap.add_argument("--th-workers", default="1,2")
    ap.add_argument("--rounds", type=int, default=6, help="bursts per level; 6 rotates every mode through every slot")
    ap.add_argument("--scenario", choices=["bursts", "all"], default="bursts",
                    help="bursts: N at once per level; all: every session in SESSIONS running together")
    ap.add_argument("--duration", type=float, default=90.0, help="--scenario all: seconds of arrivals")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-tts", action="store_true",
                    help="stop at text ready: models the phone making the voice itself")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    from jelly_mobile import sysinfo
    from jelly_mobile.mt_prompts import normalize_messages, translate_messages
    from mt_queue import JELLY_MODELS, mem, model_gb
    from pipeline import ASR_MODEL, MODES, ZH_TTS_MODEL, ThTTS

    levels = [int(x) for x in args.levels.split(",")]
    th_cfgs = [0] if args.no_tts else [int(x) for x in args.th_workers.split(",")]
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "tts_out").mkdir(exist_ok=True)

    need = (model_gb(ASR_MODEL) + model_gb(JELLY_MODELS / args.mt) + model_gb(ZH_TTS_MODEL)) * 1.25 \
        + 10 + 4 * max(th_cfgs)
    if args.no_tts:
        need -= model_gb(ZH_TTS_MODEL) * 1.25
    st = sysinfo.memory_state()
    before = mem()
    print(f"[mem] before load: {before}  need ~{need:.0f} GB", flush=True)
    if st.total_gb - st.wired_gb < need * 1.3 and not args.force:
        print("หยุดก่อน: ความจำไม่พอ ใส่ --force ถ้าจะวัดต่อ (ตัวเลขจะไม่น่าเชื่อถือ)", file=sys.stderr)
        return 2

    ctx = mp.get_context("spawn")
    q_out = ctx.Queue()
    q_asr, q_mt, q_zh = ctx.Queue(), ctx.Queue(), ctx.Queue()
    procs = [ctx.Process(target=asr_worker, args=(q_asr, q_out), daemon=True),
             ctx.Process(target=mt_worker, args=(q_mt, q_out, args.mt), daemon=True),
             ctx.Process(target=zh_worker, args=(q_zh, q_out), daemon=True)][: 2 if args.no_tts else 3]
    t_load = time.monotonic()
    th_workers = [ThTTS() for _ in range(max(th_cfgs))]
    for p in procs:
        p.start()
    ready = set()
    while len(ready) < len(procs):
        ev = q_out.get(timeout=300)
        if ev[0] == "ready":
            ready.add(ev[1])
    for w in th_workers:
        w.wait_ready()
    after = mem()
    print(f"[load] all workers ready in {time.monotonic() - t_load:.1f}s  mem {after}", flush=True)

    cases = [json.loads(l) for l in (HERE / "data/pipeline_cases.jsonl").read_text().splitlines() if l.strip()]
    by_lang: dict[str, list[dict]] = {}
    for c in cases:
        by_lang.setdefault(c["lang"], []).append(c)
    mode_list = list(MODES)

    def burst(n: int, offset: int, th_q: "queue.Queue") -> list[dict]:
        sched = []
        for i in range(n):
            mode = mode_list[(i + offset) % len(mode_list)]
            pool = by_lang[MODES[mode][0]]
            sched.append({"t": 0.0, "mode": mode, "session": None,
                          "case": pool[(i // len(mode_list) + offset) % len(pool)]["id"]})
        rows = run(sched, th_q)
        for r in rows:
            r["n"] = n
            r["burst_done"] = max(x.get("tts_done", x["text_ready"]) for x in rows)
        return rows

    def run(sched: list[dict], th_q: "queue.Queue") -> list[dict]:
        """Each request enters ASR at its own time t (seconds after start); every
        time recorded on it is measured from that arrival."""
        jobs: dict[int, dict] = {}
        for rid, s in enumerate(sched):
            _, steps, tgt = MODES[s["mode"]]
            jobs[rid] = {"rid": rid, **s, "tgt": tgt, "steps": steps, "step": 0}
        order = sorted(jobs.values(), key=lambda j: j["t"])

        def send_mt(j: dict, text: str) -> None:
            s = j["steps"][j["step"]]
            msgs = normalize_messages(text, s[1]) if s[0] == "norm" else translate_messages(text, s[1], s[2])
            q_mt.put((j["rid"], j["step"], msgs))

        t0 = time.monotonic()
        nxt, left = 0, len(jobs)
        while left:
            el = time.monotonic() - t0
            while nxt < len(order) and order[nxt]["t"] <= el:
                j = order[nxt]
                nxt += 1
                q_asr.put((j["rid"], str(HERE / "data/audio" / f"{j['case']}.wav"), MODES[j["mode"]][0]))
            wait = order[nxt]["t"] - el if nxt < len(order) else 120
            try:
                ev = q_out.get(timeout=max(0.001, wait))
            except queue.Empty:
                if nxt >= len(order):
                    raise
                continue
            kind, rid = ev[0], ev[1]
            j = jobs[rid]
            now = time.monotonic() - t0 - j["t"]
            if kind == "asr":
                j["asr"], j["transcript"] = now, ev[2]
                send_mt(j, ev[2])
            elif kind == "mt":
                j.setdefault("mt_steps", []).append({"at": now, "out": ev[3]})
                if j["step"] + 1 < len(j["steps"]):
                    j["step"] += 1
                    send_mt(j, ev[3])
                else:
                    j["text_ready"] = now
                    if args.no_tts:
                        left -= 1
                    else:
                        (q_zh if j["tgt"] == "zh" else th_q).put((rid, ev[3]))
            elif kind == "tts_first":
                j["first_audio"] = now
            elif kind == "tts_done":
                j["tts_done"], j["out_audio_s"] = now, ev[2]
                left -= 1
        for j in jobs.values():
            j.pop("steps")
        return list(jobs.values())

    def pct(xs: list[float], p: float) -> float:
        xs = sorted(xs)
        return xs[min(len(xs) - 1, max(0, round(p / 100 * (len(xs) - 1))))]

    def summary(rows: list[dict]) -> dict:
        out = {"text_ready": {"p50": statistics.median(r["text_ready"] for r in rows),
                              "max": max(r["text_ready"] for r in rows)}}
        for tgt in ("zh", "th"):
            xs = [r["first_audio"] for r in rows if r["tgt"] == tgt and "first_audio" in r]
            if xs:
                out[f"first_audio_{tgt}"] = {"n": len(xs), "p50": statistics.median(xs),
                                             "p90": pct(xs, 90), "max": max(xs)}
        return out

    def all_at_once() -> list[dict]:
        rng = random.Random(args.seed)
        sched: list[dict] = []
        for name, modes, period in SESSIONS:
            t, i = rng.uniform(0, period), 0
            while t < args.duration:
                mode = modes[i % len(modes)]
                pool = by_lang[MODES[mode][0]]
                sched.append({"t": round(t, 3), "mode": mode, "session": name,
                              "case": pool[(i + len(sched)) % len(pool)]["id"]})
                t += period * rng.uniform(0.75, 1.25)
                i += 1
        return sched

    def session_summary(rows: list[dict]) -> dict:
        out = {}
        for name in [s[0] for s in SESSIONS] + ["all"]:
            rs = sorted((r for r in rows if name == "all" or r["session"] == name), key=lambda r: r["t"])
            d = {"n": len(rs)}
            for key in ("text_ready", "first_audio"):
                xs = [r[key] for r in rs if key in r]
                if xs:
                    third = [r[key] for r in rs[2 * len(rs) // 3:] if key in r]
                    d[key] = {"p50": statistics.median(xs), "p90": pct(xs, 90), "max": max(xs),
                              "last_third_p50": statistics.median(third) if third else None}
            out[name] = d
        return out

    results = []
    try:
        if args.scenario == "all":
            sched = all_at_once()
            span = max(x["t"] for x in sched)
            print(f"[scenario all] {len(sched)} requests over {span:.0f}s = {len(sched) / span:.2f} per second",
                  flush=True)
        for k in th_cfgs:
            if args.scenario == "all":
                th_q = queue.Queue()
                threads = [threading.Thread(target=th_thread, args=(th_workers[i], i, th_q, q_out), daemon=True)
                           for i in range(k)]
                for t in threads:
                    t.start()
                burst(6, 0, th_q)                   # warm every path
                t_run = time.monotonic()
                rows = run(sched, th_q)
                wall = time.monotonic() - t_run
                s = session_summary(rows)
                results.append({"th_workers": k, "scenario": "all", "wall_s": wall, "summary": s, "rows": rows})
                for name, d in s.items():
                    tr, fa = d.get("text_ready", {}), d.get("first_audio", {})
                    fa_txt = (f"  voice {fa['p50']:.2f}/{fa['p90']:.2f}/{fa['max']:.2f} (last third {fa['last_third_p50']:.2f})"
                              if fa else "")
                    print(f"th_workers={k} {name:14} n={d['n']:3}  text {tr['p50']:.2f}/{tr['p90']:.2f}/{tr['max']:.2f}"
                          f" (last third {tr['last_third_p50']:.2f}){fa_txt}", flush=True)
                for _ in threads:
                    th_q.put(None)
                for t in threads:
                    t.join()
                continue
            th_q: "queue.Queue" = queue.Queue()
            threads = [threading.Thread(target=th_thread, args=(th_workers[i], i, th_q, q_out), daemon=True)
                       for i in range(k)]
            for t in threads:
                t.start()
            burst(6, 0, th_q)                       # warm every path and the MT batch shapes
            burst(max(levels), 3, th_q)
            for n in levels:
                rows = []
                for r in range(args.rounds):
                    rows += burst(n, r, th_q)
                    time.sleep(0.3)
                s = summary(rows)
                results.append({"th_workers": k, "n": n, "summary": s, "rows": rows})
                zh, th = s.get("first_audio_zh", {}), s.get("first_audio_th", {})
                print(f"th_workers={k} N={n:2}  text {s['text_ready']['p50']:.2f}/{s['text_ready']['max']:.2f}"
                      f"  zh-voice {zh.get('p50', 0):.2f}/{zh.get('max', 0):.2f}"
                      f"  th-voice {th.get('p50', 0):.2f}/{th.get('max', 0):.2f}", flush=True)
            for _ in threads:
                th_q.put(None)
            for t in threads:
                t.join()
    finally:
        for q in (q_asr, q_mt, q_zh):
            q.put(None)
        for p in procs:
            p.join(timeout=20)
            if p.is_alive():
                p.terminate()
        for w in th_workers:
            w.close()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    tag = ("-all" if args.scenario == "all" else "") + ("-notts" if args.no_tts else "")
    out = RESULTS / f"concurrency-{args.mt}{tag}-{stamp}.json"
    out.write_text(json.dumps({
        "meta": {"mt": args.mt, "levels": levels, "th_workers": th_cfgs, "rounds": args.rounds,
                 "no_tts": args.no_tts, "scenario": args.scenario, "duration": args.duration,
                 "seed": args.seed, "sessions": SESSIONS,
                 "mem_before": before, "mem_after_load": after, "mem_end": mem(),
                 "machine": platform.platform(), "audio": "macOS say 16 kHz"},
        "results": results}, ensure_ascii=False, indent=1))
    print(f"\n[saved] {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
