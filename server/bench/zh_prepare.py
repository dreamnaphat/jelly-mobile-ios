"""More real Chinese clips for comparing Chinese recognizers -> data/real/zh_clips.jsonl (never committed).

    .venv-mt/bin/python bench/zh_prepare.py
MagicData Guangzhou Cantonese TTS-lite (one speaker), Common Voice zh-HK (many speakers), FLEURS cmn dev,
KeSpeech test rows labelled Zhongyuan (more of them than real_prepare.py takes), plus its Henan clips.
fleurs_cmn/ is the first ~90 MB of FLEURS' data/cmn_hans_cn/audio/dev.tar.gz, unpacked by hand.
"""
import json, random, re, subprocess, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

D = Path(__file__).resolve().parent / "data/real"; W = D / "wav"; HF = "https://huggingface.co/"; random.seed(11); rows = []
def get(url, as_json=False):
    for k in range(6):
        try:
            b = urllib.request.urlopen(url, timeout=60).read()
            return json.loads(b) if as_json else b
        except Exception as e: err = e; time.sleep(1.5 * (k + 1))
    print("skipped", str(url)[:120], err)
def add(cid, set_, text, data):
    src = W / f"_{cid}"; src.write_bytes(data)
    r = subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(W / f"{cid}.wav")], capture_output=True)
    src.unlink()
    if r.returncode == 0: rows.append({"id": cid, "set": set_, "text": text})

def cantonese_gz():
    repo = "MagicDataTech/magicdata-dialect-cantonese-tts-lite"
    F = [f["path"] for f in get(f"{HF}api/datasets/{repo}/tree/main?recursive=true", True)]
    q = lambda p: f"{HF}datasets/{repo}/resolve/main/" + urllib.parse.quote(p)
    lines = [l.split("\t", 1) for l in get(q(next(p for p in F if p.endswith(".txt")))).decode("utf-8-sig").splitlines() if "\t" in l]
    where = {Path(p).name: p for p in F if p.endswith(".wav")}
    with ThreadPoolExecutor(10) as ex: got = list(ex.map(lambda l: get(q(where[l[0]])) if l[0] in where else None, lines))
    for i, (l, b) in enumerate(zip(lines, got)):
        if b: add(f"gzy{i:03d}", "yue-guangzhou", l[1].strip(), b)

def cantonese_hk():
    api = "https://datasets-server.huggingface.co/rows?dataset=cantonese-dev/cantonese-hk-8545&config=default&split=train"
    total = get(api + "&offset=0&length=1", True)["num_rows_total"]
    with ThreadPoolExecutor(5) as ex: pages = list(ex.map(lambda o: get(f"{api}&offset={o}&length=20", True), random.sample(range(0, total - 20, 20), 60)))
    pick = []
    for p in pages: pick += [r["row"] for r in (p or {}).get("rows", []) if len(r["row"]["sentence"]) >= 8 and not re.search("[A-Za-z0-9]", r["row"]["sentence"])][:4]
    with ThreadPoolExecutor(10) as ex: got = list(ex.map(lambda r: get(r["audio"][0]["src"]), pick))
    for i, (r, b) in enumerate(zip(pick, got)):
        if b: add(f"cvh{i:03d}", "yue-hongkong", r["sentence"], b)

def mandarin():
    seen, k = set(), 0
    for l in open(D / "fleurs_cmn/dev.tsv", encoding="utf-8"):
        c = l.split("\t"); p = D / "fleurs_cmn/dev" / c[1]
        if p.exists() and c[0] not in seen and not re.search("[A-Za-z0-9]", c[2]):
            seen.add(c[0]); add(f"flc{k:03d}", "mandarin", c[2], p.read_bytes()); k += 1

def zhongyuan():
    def page(off):
        q = urllib.parse.urlencode({"dataset": "TwinkStart/KeSpeech", "config": "default", "split": "test", "where": "\"Dialect\"='Zhongyuan'", "offset": off, "length": 5})
        return [(r["row"], get(r["row"]["audio"][0]["src"])) for r in (get("https://datasets-server.huggingface.co/filter?" + q, True) or {}).get("rows", [])]
    with ThreadPoolExecutor(6) as ex: got = [x for p in ex.map(page, range(30, 3200, 75)) for x in p]
    for i, (r, b) in enumerate(got):
        if b: add(f"kez{i:03d}", "zhongyuan", r["Text"], b)

with ThreadPoolExecutor(4) as ex: [f.result() for f in [ex.submit(g) for g in (cantonese_gz, cantonese_hk, mandarin, zhongyuan)]]
rows += [{k: r[k] for k in ("id", "set", "text")} for r in map(json.loads, open(D / "clips.jsonl")) if r["set"] == "henan"]
rows.sort(key=lambda r: r["id"])
(D / "zh_clips.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
for s in sorted({r["set"] for r in rows}):
    x = [r for r in rows if r["set"] == s]; print(s, len(x), [r["text"] for r in x[:4]])
