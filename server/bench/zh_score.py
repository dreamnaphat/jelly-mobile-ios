"""Score zh_models.py output: CER with paired bootstrap, question marks, output with nobody talking.

    .venv-mt/bin/python bench/zh_score.py
Both sides go to simplified characters, numerals to Chinese numerals, and spelling variants that sound the
same (啊/呀, 嚟/黎, 返/翻 ...) to one form, so only what was heard counts.
"""
import json, random, re
from pathlib import Path
from opencc import OpenCC
from real_asr import D, dist
t2s = OpenCC("t2s"); N = "零一二三四五六七八九"
SAME = [("呀", "啊"), ("哇", "啊"), ("吖", "啊"), ("黎", "嚟"), ("来", "嚟"), ("翻", "返"), ("係", "系"), ("俾", "畀"), ("比", "畀"), ("被", "畀"), ("嗰", "个"), ("噶", "㗎"), ("嘎", "㗎"), ("架", "㗎"), ("尐", "啲"), ("d", "啲"), ("训", "瞓"),
        ("系度", "喺度"), ("喺", "系"), ("噉", "咁"), ("甘", "咁"), ("无", "冇"), ("没", "冇"), ("佢", "他"), ("她", "他"), ("它", "他"), ("地", "哋"), ("的", "哋"), ("得", "哋"), ("两", "二"), ("嘞", "啦"), ("喇", "啦"), ("您", "你"), ("唻", "嚟"), ("里", "哩"), ("着", "住"), ("著", "住"), ("惗", "谂"), ("做", "作")]
def num(s):
    if s.startswith("0") or len(s) > 8: return "".join(N[int(x)] for x in s)
    def small(n):
        o, z = "", False
        for u, c in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            q, n = divmod(n, u)
            if q: o += ("零" if z and o else "") + N[q] + c; z = False
            else: z = True
        return o
    n = int(s); r = (small(n // 10000) + "万" if n >= 10000 else "") + small(n % 10000)
    return re.sub("^一十", "十", r) or "零"
def norm(t):
    t = re.sub(r"(\d+(?:\.\d+)?)%", r"百分之\1", t2s.convert(t).lower())
    t = re.sub(r"(\d+)\.(\d+)", lambda m: num(m[1]) + "点" + "".join(N[int(x)] for x in m[2]), t)
    t = re.sub(r"\d{4}(?=年)", lambda m: "".join(N[int(x)] for x in m[0]), t)
    t = re.sub(r"\d+", lambda m: num(m[0]), t)
    t = re.sub(r"[^\w]", "", t).replace("_", "").replace("儿", "")
    for a, b in SAME: t = t.replace(a, b)
    return t
def load(name, quant="8bit"):
    R = {}
    for p in D.glob(f"zh-{name}-{quant}-*.json"):
        for r in json.load(open(p)):
            a, b = norm(r["ref"]), norm(r["hyp"]); R[r["level"], r["set"], r["lang"], r["id"]] = {**r, "err": dist(a, b), "n": len(a)}
    return R
cer = lambda x: 100 * sum(r["err"] for r in x) / max(1, sum(r["n"] for r in x))
if __name__ == "__main__":
    A, B = load("qwen"), load("dialect"); rng = random.Random(1)
    print(f"{'level':6}{'set':14}{'lang':10}{'n':>4} {'qwen':>6} {'dialect':>8}  95% of difference   exact q/d   clips better/worse")
    for g in sorted({k[:3] for k in A if k in B and k[1] != "nospeech"}, key=lambda g: (g[1], g[2], ("wav", "wav10", "wav5").index(g[0]))):
        K = [k for k in A if k[:3] == g and k in B]; a, b = [A[k] for k in K], [B[k] for k in K]; d = []
        for _ in range(1000):
            s = rng.choices(range(len(K)), k=len(K)); d.append(cer([b[i] for i in s]) - cer([a[i] for i in s]))
        d.sort()
        print(f"{g[0]:6}{g[1]:14}{g[2]:10}{len(K):4} {cer(a):6.1f} {cer(b):8.1f}  {d[25]:+6.1f} .. {d[974]:+5.1f}   {sum(r['err'] == 0 for r in a):4}/{sum(r['err'] == 0 for r in b):<4}  {sum(y['err'] < x['err'] for x, y in zip(a, b)):4}/{sum(y['err'] > x['err'] for x, y in zip(a, b))}")
    for n, R in (("qwen", A), ("dialect", B)):
        q = [r for r in R.values() if r["level"] == "wav" and re.search("[?？]", r["ref"])]; s = [r for r in R.values() if r["level"] == "wav" and r["set"] in ("henan", "mandarin", "yue-guangzhou") and not re.search("[?？]", r["ref"])]
        print(n, "question mark kept", sum(bool(re.search("[?？]", r["hyp"])) for r in q), "/", len(q), " added to statements", sum(bool(re.search("[?？]", r["hyp"])) for r in s), "/", len(s))
        print("   nobody talking:", [(r["id"], r["lang"][:2], r["hyp"][:24]) for r in R.values() if r["set"] == "nospeech" and r["hyp"]])
