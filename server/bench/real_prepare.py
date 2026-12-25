"""Turn the downloaded real-speech sets into 16 kHz mono clips + data/real/clips.jsonl (never committed).

    .venv-mt/bin/python bench/real_prepare.py
Sources: Data Wow/VISAI Thai Elderly Speech (healthcare), MagicData Henan TTS-lite (Zhengzhou),
KeSpeech test rows labelled Zhongyuan, MultiMed Chinese test.
"""
import csv, io, json, random, subprocess, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pyarrow.parquet as pq

D = Path(__file__).resolve().parent / "data/real"; W = D / "wav"; random.seed(7); rows = []
def conv(src, cid):
    out = W / f"{cid}.wav"
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(out)], check=True, capture_output=True)
def add(cid, set_, spk, text, src): rows.append({"id": cid, "set": set_, "speaker": spk, "text": text}); conv(src, cid)

have = {p.stem: p for p in (D / "thai/data").rglob("*.wav")}
man = [r for r in csv.DictReader(open(D / "thai_manifest/manifest.csv", encoding="utf-8-sig")) if r["id"] in have and r["source"] == "own_healthcare"]
by = {}
for r in man: by.setdefault(r["speaker"], []).append(r)
print("thai speakers", {k: len(v) for k, v in by.items()})
pick, seen = [], set()
for v in by.values(): random.shuffle(v)
while len(pick) < 120 and any(by.values()):
    for v in by.values():
        if v and len(pick) < 120:
            r = v.pop()
            if r["text"] not in seen: seen.add(r["text"]); pick.append(r)
for i, r in enumerate(pick): add(f"tha{i:03d}", "thai", r["speaker"], r["text"], have[r["id"]])

root = next((D / "henan").glob("Henan*"))
for i, line in enumerate(l for l in (root / "ProsodyLabeling/txt.txt").read_text(encoding="utf-8-sig").splitlines() if "\t" in l):
    f, t = line.split("\t", 1); add(f"hen{i:03d}", "henan", "hen1", t.strip(), root / "wav" / f)

t = pq.read_table(next((D / "multimed").rglob("*.parquet"))).to_pylist()
t = [r for r in t if 2 <= r["duration"] <= 15]; random.shuffle(t)
for i, r in enumerate(t[:60]):
    p = W / f"_m{i}"; p.write_bytes(r["audio"]["bytes"]); add(f"med{i:03d}", "multimed", "?", r["text"], p); p.unlink()

def page(off):
    q = urllib.parse.urlencode({"dataset": "TwinkStart/KeSpeech", "config": "default", "split": "test", "where": "\"Dialect\"='Zhongyuan'", "offset": off, "length": 1})
    for k in range(4):
        try:
            r = json.load(urllib.request.urlopen("https://datasets-server.huggingface.co/filter?" + q, timeout=20))["rows"][0]["row"]
            return r, urllib.request.urlopen(r["audio"][0]["src"], timeout=20).read()
        except Exception: time.sleep(1 + k)
with ThreadPoolExecutor(6) as ex: got = [g for g in ex.map(page, range(5, 3239, 54)) if g]
for i, (r, b) in enumerate(got):
    p = W / f"_k{i}"; p.write_bytes(b); add(f"kes{i:03d}", "kespeech", r["WavPath"].split("/")[1], r["Text"], p); p.unlink()
(D / "clips.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
for s in ("thai", "henan", "multimed", "kespeech"):
    x = [r for r in rows if r["set"] == s]; print(s, len(x), "speakers", len({r["speaker"] for r in x}), [r["text"] for r in x[:5]])
