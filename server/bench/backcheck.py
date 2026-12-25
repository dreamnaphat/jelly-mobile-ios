"""Does a back-translation let the Thai speaker see that the Mandarin is wrong?

    uv run python bench/backcheck.py out.json     # translate every pair back, two prompts
    then read source and back-translation side by side, without looking at "wrong"

data/back_pairs.tsv: written by hand before any output was seen, right and deliberately wrong.
data/mt_checked.jsonl: Thai, the Mandarin a model gave, and whether its meaning is wrong
(read by Claude, not by a Chinese speaker).
"""
import json, queue, statistics as st, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from jelly_mobile.engine import mlx_mt_worker                       # noqa: E402
from jelly_mobile.mt_prompts import back_messages, has_wrong_script  # noqa: E402

qi, qo = queue.Queue(), queue.Queue()
threading.Thread(target=mlx_mt_worker, args=(qi, qo), daemon=True).start()
qo.get()


def ask(m):
    t = time.perf_counter()
    qi.put((0, m))
    return qo.get()[2], time.perf_counter() - t


rows = [{**json.loads(x), "dir": "th"} for x in (HERE / "data/mt_checked.jsonl").read_text().splitlines()]
rows = [{"id": r["id"], "dir": "th", "said": r["th"], "out": r["zh"], "wrong": r["wrong"]} for r in rows]
for n, x in enumerate((HERE / "data/back_pairs.tsv").read_text().splitlines(), 1):
    d, said, out, label = x.split("\t")
    rows.append({"id": f"bp{n:02d}", "dir": d, "said": said, "out": out, "wrong": label == "wrong"})
pair = lambda r: ("zh", "th") if r["dir"] == "th" else ("th", "zh")                       # noqa: E731
PROMPTS = {"plain": lambda r: back_messages(r["out"], *pair(r))[:1] + back_messages(r["out"], *pair(r))[-1:],
           "examples": lambda r: back_messages(r["out"], *pair(r))}
for name, build in PROMPTS.items():
    ask(build(rows[0])), ask(build(rows[-1]))
    times = []
    for r in rows:
        r[name], s = ask(build(r))
        times.append(s)
    stray = sum(has_wrong_script(r[name], pair(r)[1]) for r in rows)
    print(f"{name:9} p50 {st.median(times):.2f}s  max {max(times):.2f}s  wrong script {stray}/{len(rows)}")
Path(sys.argv[1]).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
