"""Real Henan speakers telling stories, from Phonemica 乡音苑 (CC BY-NC-SA 4.0: testing only, never committed).

    .venv-mt/bin/python bench/real_stories.py fetch            # 12 mp3, 11 MB, and their transcripts
    .venv-mt/bin/python bench/real_stories.py cut              # 4-12 s pieces, cut at the quietest point
    .venv/bin/python bench/real_stories.py asr qwen|dialect    # -> data/real/phonemica/asr-*.json
    .venv-mt/bin/python bench/real_stories.py score
    .venv/bin/python bench/real_stories.py mt out-name [A.2.1] # both recognizers through the server's A.1 (or the modes named)
The site's line times are rough, so each story is scored as a whole: all pieces joined against all lines joined.
"""
import html, json, random, re, subprocess, sys, wave
from pathlib import Path
D = Path(__file__).resolve().parent / "data/real/phonemica"; SITE = "https://phonemica.net/x/"
READ, TOLD, LOOSE = "read aloud", "told in dialect", "tidied text"  # tidied: the volunteer did not write word for word, so no fair error rate
STORIES = {  # page id: (place, kind, seconds that have a transcript)
    "543746312bd553930782ab40/0": ("Kaifeng city", READ, 999), "543746312bd553930782ab4f/0": ("Kaifeng Weishi", TOLD, 999),
    "5437483a2bd553180882ab67/0": ("Xingyang", LOOSE, 999), "543746312bd553930782ab8a/0": ("Nanle", LOOSE, 999),
    "543746312bd553930782ab10/0": ("Xinxian", READ, 999), "543746312bd553930782ab2c/0": ("Guangshan", READ, 999),
    "543746312bd553930782ab39/0": ("Shangshui", TOLD, 45), "543746312bd553930782ab69/0": ("Xinyang", TOLD, 999),
    "543746312bd553930782ab8c/0": ("Luoning", TOLD, 999), "543748232bd553180882ab1e/0": ("Luyi", TOLD, 999),
    "543748542bd553180882abc1/0": ("Luoyang", TOLD, 999), "5aa5e39a2bd5537b56f33087/1": ("Suixian", TOLD, 23)}
name = lambda i: i.replace("/", "_")

def fetch():
    D.mkdir(parents=True, exist_ok=True); pages = {}
    for i in STORIES:
        h = subprocess.run(["curl", "-sL", "-m", "60", SITE + i], capture_output=True, text=True).stdout; lanes = {}
        for part in h.split('<div class="tierlane"')[1:]:
            a = re.findall(r'data-begin="([\d.]+)" data-end="([\d.]+)"[^>]*>\s*<span class="anntext"[^>]*>(.*?)</span>', part, re.S)
            lanes[re.search(r'data-tier="([^"]+)"', part)[1]] = sorted([float(b), float(e), html.unescape(re.sub("<[^>]+>", "", x)).strip()] for b, e, x in a)
        pages[i] = {k: [a for a in v if a[2]] for k, v in lanes.items()}
        mp3 = D / f"{name(i)}.mp3"
        if not mp3.exists(): subprocess.run(["curl", "-sL", "-m", "90", re.search(r"https://files\.xyy\.tw/[^\"']+\.mp3", h)[0], "-o", str(mp3)], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(mp3), str(mp3.with_suffix(".wav"))], check=True)
        print(i, STORIES[i][0], {k: len(v) for k, v in pages[i].items()})
    json.dump(pages, open(D / "pages.json", "w"), ensure_ascii=False, indent=1)

def cut(lo=4.0, hi=12.0, win=0.3):
    import numpy as np
    (D / "cut").mkdir(exist_ok=True); [p.unlink() for p in (D / "cut").glob("*.wav")]
    for i, (_, _, end) in STORIES.items():
        with wave.open(str(D / f"{name(i)}.wav")) as w: x = np.frombuffer(w.readframes(w.getnframes()), np.int16)[:end * 16000]
        s = 0; k = 0
        while s < len(x):
            e = len(x)
            if e - s > hi * 16000:
                step, n = 480, int(win * 16000); at = range(s + int(lo * 16000), s + int(hi * 16000) - n, step)
                e = min(at, key=lambda a: float(np.abs(x[a:a + n].astype(float)).mean())) + n // 2
            with wave.open(str(D / "cut" / f"{name(i)}-{k:02d}.wav"), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(x[s:e].tobytes())
            s = e; k += 1
        print(STORIES[i][0], k, "pieces")

# General Henan words. 冒肚 is also in the Weishi story, so this list had a small head start; it did not help anyway.
CONTEXT = {"topic": "说话人讲的是河南开封话（中原官话）。",
           "words": "说话人讲的是河南开封话（中原官话）。常用词：俺 恁 啥 咋 弄啥 中 不中 得劲 不得劲 夜儿个 今儿个 后晌 清早 黑了 木有 木事 搁 恁些 可 哩 嘞 晌午 冒肚 干哕 心口 胳老拜 脊梁 使哩慌"}
def asr(which, context=""):
    import mlx_audio.stt.models.base  # noqa: F401
    from mlx_audio.stt.utils import load_model
    m = load_model({"qwen": "/Users/dream2/projects/jelly/models/qwen3-asr-1.7b-8bit", "dialect": str(D.parents[3] / "models/cn-multidialect-asr-mlx-8bit")}[which])
    out = {p.stem: m.generate(str(p), language="Chinese", max_tokens=300, verbose=False, system_prompt=CONTEXT.get(context)).text.strip() for p in sorted((D / "cut").glob("*.wav"))}
    json.dump(out, open(D / f"asr-{which}{context}.json", "w"), ensure_ascii=False, indent=1); print(which, context, len(out))

NOTE = re.compile(r"（[^）]*）|\([^)]*\)|（.*$")
def reference(page, end, lane="default"):
    page = {k: [x for x in v if x[1] <= end or x[0] < end - 5] for k, v in page.items()}; a = page.get(lane, [])
    if lane == "default" and len(page.get("mandarin", [])) > len(a): a = a + [m for m in page["mandarin"] if m[0] >= a[-1][1] - 1]  # Nanle: only the start is in dialect spelling
    return "".join(NOTE.sub("", x[2]) for x in a).replace("秀才，县令，一串钱 ", "")

VARIANT = [("歪们", "我们"), ("粘们", "人家们"), ("小瘦", "小时候"), ("时铁", "时候"), ("有瘦", "有时候"), ("几哟", "几个"), ("多枪", "多"), ("某少", "没少"), ("都某", "都没"), ("也某", "也没"), ("有某", "又没"), ("奏似", "就是"), ("也似", "也是"), ("你似", "你是"), ("说似", "说是"), ("淫儿", "人"), ("洛宁淫", "洛宁人"),
           ("类", "嘞"), ("哩", "嘞"), ("咧", "嘞"), ("唻", "嘞"), ("的", "嘞"), ("得", "嘞"), ("地", "嘞"), ("了", "嘞"), ("喽", "嘞"), ("咯", "嘞"), ("啦", "嘞"), ("她", "他"), ("它", "他"), ("恁", "你"), ("您", "你"), ("内", "那"), ("着", "住")]
def clean(t):
    """One spelling for sounds the site's volunteers and the recognizers write differently; fillers out."""
    from zh_score import norm
    for a, b in VARIANT: t = t.replace(a, b)
    t = norm(re.sub("[嗯呃额啊哎唉哦]", "", t))
    for a, b in VARIANT: t = t.replace(a, b)
    return t

def score(a="qwen", b="dialect"):
    from real_asr import dist
    P = json.load(open(D / "pages.json")); H = {n: json.load(open(D / f"asr-{n}.json")) for n in (a, b)}; rows = []
    for i, (place, kind, end) in STORIES.items():
        ref = clean(reference(P[i], STORIES[i][2])); e = {n: dist(ref, clean("".join(H[n][k] for k in sorted(H[n]) if k.startswith(name(i))))) for n in H}
        rows.append((place, kind, len(ref), e[a], e[b])); print(f"{place:15}{kind:17}{len(ref):5} chars  {a} {100 * e[a] / len(ref):5.1f}  {b} {100 * e[b] / len(ref):5.1f}")
    rng = random.Random(1); rate = lambda R, c: 100 * sum(r[c] for r in R) / sum(r[2] for r in R)
    for kind in (READ, TOLD, LOOSE):
        R = [r for r in rows if r[1] == kind]; d = sorted(rate(s, 4) - rate(s, 3) for s in (rng.choices(R, k=len(R)) for _ in range(2000)))
        print(f"== {kind}: {len(R)} speakers  {a} {rate(R, 3):.1f}  {b} {rate(R, 4):.1f}  difference {d[50]:+.1f} .. {d[1949]:+.1f}")

def mt(out="mt", *modes):
    """Recognized pieces, and the volunteers' own dialect lines, through the server's page A steps."""
    from mlx_lm import load
    from mlx_lm.generate import BatchGenerator
    from mlx_lm.sample_utils import make_sampler
    from jelly_mobile.modes import MODES, messages_for
    model, tok = load("/Users/dream2/projects/jelly/models/qwen3.6-35b-a3b-4bit")
    def ask(batch):
        gen = BatchGenerator(model, max_tokens=300, sampler=make_sampler(temp=0.0), stop_tokens=[[t] for t in set(tok.eos_token_ids)], completion_batch_size=16)
        ids = gen.insert([tok.encode(tok.apply_chat_template(m, add_generation_prompt=True, tokenize=False, enable_thinking=False), add_special_tokens=False) for m in batch], [300] * len(batch))
        got = {i: [] for i in ids}; left = set(ids)
        while left:
            for r in gen.next()[1]:
                if r.finish_reason != "stop": got[r.uid].append(r.token)
                if r.finish_reason: left.discard(r.uid)
        gen.close(); return [tok.decode(got[i]).strip() for i in ids]
    P = json.load(open(D / "pages.json")); told = [i for i in STORIES if STORIES[i][1] != READ]; jobs = {}
    for n in ("qwen", "dialect"):
        for k, t in json.load(open(D / f"asr-{n}.json")).items():
            if len(t) > 3 and any(k.startswith(name(i)) for i in told): jobs[f"{n}|{k}"] = t
    for i in told:
        for k, (b, _, t) in enumerate(P[i]["default"]): jobs[f"line|{name(i)}-{k:02d}"] = NOTE.sub("", t)
    text = sorted(set(jobs.values())); done = {}
    for mode in modes or ("A.1",):
        cur = text
        for step in MODES[mode].steps:
            cur = [x for k in range(0, len(cur), 48) for x in ask([messages_for(step, t) for t in cur[k:k + 48]])]
        done[mode] = dict(zip(text, cur))
    json.dump({k: {"text": t, **{m: done[m][t] for m in done}} for k, t in jobs.items()}, open(D / f"{out}.json", "w"), ensure_ascii=False, indent=1); print(len(jobs))

if __name__ == "__main__":
    step, *arg = sys.argv[1:]
    if step == "fetch": fetch()
    elif step == "cut": cut()
    elif step == "asr": asr(*arg)
    elif step == "score": score(*arg)
    elif step == "mt": mt(*arg)
