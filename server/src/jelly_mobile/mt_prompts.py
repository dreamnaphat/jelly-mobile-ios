"""MT prompts, copied from Jelly (/Users/dream2/projects/jelly/src/jelly/mt.py and config.py).

Copied rather than imported: Jelly is a separate live project and must not be a
dependency. The wording is Jelly's measured wording — change it only with an
eval run (bench/data/mt_cases.jsonl, bench/data/kaifeng_cases.jsonl).

Two lessons from Jelly that these prompts encode:
  * a neutral "faithful, literal translator" role, not a church interpreter
    role — the latter made the 9B insert blessings that were not in the source;
  * thinking must be switched off through the chat template
    (enable_thinking=False), not with a "/no_think" suffix.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pypinyin import lazy_pinyin

LANG_NAME = {"th": "ภาษาไทย (Central Thai)", "zh": "ภาษาจีนกลาง (Mandarin Chinese)"}

TRANSLATE_SYSTEM = (
    "You are a faithful, literal translator between Thai and Mandarin Chinese. "
    "Translate the user's text into {tgt}. Output ONLY the translation — nothing "
    "else: no explanations, no quotes, no romanization. Translate every clause "
    "completely and exactly; do NOT add, omit, summarize, or answer anything, and "
    "do NOT insert greetings, blessings, or religious phrases that are not in the "
    "source. If the text is a question, translate it as a question. Use natural "
    "spoken register. Keep all names, numbers, dates and units. Write numbers as "
    "spoken words in the target language (e.g. chapter and verse references spelled "
    "out). For Thai output use the polite particle \"ค่ะ\" only (the Thai interpreter "
    "voice is female — 11 Aug). "
    "Never invent or quote Bible verse text from memory.{glossary}"
)

# Added for page A only. Kept this short on purpose: a longer version that explained how to spot
# questions made patients' statements worse (docs/benchmarks.md sections 10-12).
CLINIC = " The speakers are a doctor and a patient in a clinic."

# Dialect -> standard Mandarin. ASR keeps dialect words (弄啥嘞, 得劲, 夜个, 恁)
# because they are ordinary characters, so the rewrite has to be a text step.
NORMALIZE_SYSTEM = (
    "你是中文方言规范化助手。请把用户输入的{dialect}改写成标准普通话。"
    "只输出改写后的句子，不要解释、不要加引号、不要回答问题。"
    "意思必须完全不变：不增加、不删减、不概括。"
    "只替换方言词汇和方言语法，其余照原样保留。"
    "如果输入已经是标准普通话，就原样输出。"
    "保留所有人名、地名、数字、日期和单位。{glossary}"
)

DIALECT_NAME = {
    "kaifeng": "开封话（中原官话郑开片）",
    "henan": "河南方言（中原官话）",
    "cantonese": "粤语（香港话）",      # Jelly 9 Oct: 6/6 with this name
    "zh": "中文方言",
}

# Jelly's glossary is church vocabulary. The clinic will need its own medical
# terms; that is Phase 1 work, so this copy is unchanged for the benchmark.
GLOSSARY: dict[str, dict[str, str]] = {
    "zh2zh": {},
    "th2zh": {
        "พระเจ้า": "上帝", "พระเยซู": "耶稣", "พระคริสต์": "基督", "อาเมน": "阿们",
        "พระคัมภีร์": "圣经", "คริสตจักร": "教会", "นมัสการ": "敬拜",
    },
    "zh2th": {
        "上帝": "พระเจ้า", "耶稣": "พระเยซู", "基督": "พระคริสต์", "阿们": "อาเมน",
        "圣经": "พระคัมภีร์", "教会": "คริสตจักร", "敬拜": "นมัสการ",
    },
}


# Thai -> Mandarin medical terms. Written by Claude: a Thai/Chinese speaker still has to check them.
CLINIC_TERMS: dict[str, str] = json.loads(
    Path(__file__).with_name("clinic_glossary.json").read_text(encoding="utf-8"))
# Kaifeng and Henan words for the body, symptoms and time -> Mandarin, from published word lists
# (docs/benchmarks.md section 16). Without them 后儿个 "the day after tomorrow" became "tomorrow".
KAIFENG_TERMS: dict[str, str] = json.loads(
    Path(__file__).with_name("kaifeng_glossary.json").read_text(encoding="utf-8"))


# Mandarin -> Thai words with one right answer that the model missed: 大前天 came out as "two days
# ago" and 吐血 "vomiting blood" as "coughing up blood".
THAI_TERMS: dict[str, str] = {
    "吐血": "อาเจียนเป็นเลือด", "呕血": "อาเจียนเป็นเลือด", "咳血": "ไอเป็นเลือด", "咯血": "ไอเป็นเลือด", "便血": "ถ่ายเป็นเลือด", "大便带血": "ถ่ายเป็นเลือด",
    "大前天": "เมื่อสามวันก่อน", "前天": "เมื่อวานซืน", "昨天晚上": "เมื่อคืนนี้", "昨天夜里": "เมื่อคืนนี้", "昨晚": "เมื่อคืนนี้",
    "昨天": "เมื่อวานนี้", "明天": "พรุ่งนี้", "大后天": "อีกสามวันข้างหน้า", "后天": "มะรืนนี้", "去年": "ปีที่แล้ว", "前年": "เมื่อสองปีก่อน",
}


# Dialect words that also turn up inside ordinary ones: 没有喜欢, 恶心口干, 三年时间, 黑地方.
_WHOLE = {
    "有喜": "有喜(?![欢剧事鹊爱])", "心口": "(?<!恶)心口", "小产": "小产(?![品业量权])", "黑地": "黑地(?![方板面上里])",
    "头年": "头年(?![纪轻龄底初级])", "年时": "(?<![0-9一二三四五六七八九十几两多半今去前当那每同这])年时(?![间候常代节])",
}


def _find(terms: dict[str, str], text: str) -> list[tuple[str, str]]:
    """Terms found in the text, longest first: ไอเป็นเลือด must not also match ไอ."""
    found = []
    for term in sorted(terms, key=len, reverse=True):
        if term in text and (term not in _WHOLE or re.search(_WHOLE[term], text)):
            found.append((term, terms[term]))
            text = text.replace(term, "\0")
    return found


def clinic_terms(text: str) -> list[tuple[str, str]]:
    return _find(CLINIC_TERMS, text)


def dialect_terms(text: str) -> list[tuple[str, str]]:
    return _find(KAIFENG_TERMS, text)


def _sounds(text: str) -> list[tuple[str, int]]:
    """(syllable, position) per Chinese character. 儿 only colours the syllable before it, and
    Henan speech mixes zh/ch/sh with z/c/s, so neither may block a match."""
    out = []
    for i, c in enumerate(text):
        if "\u4e00" <= c <= "\u9fff" and c != "儿":
            out.append((re.sub("^([zcs])h", r"\1", lazy_pinyin(c)[0]), i))
    return out


# Too close to everyday words: 上午 "morning" sounds the same as 晌午 "noon", 今年是 contains 年时.
_NOT_BY_SOUND = {"晌午", "年时", "年时个", "年时年", "头年", "前晌", "后晌", "黑地", "多早", "才刚", "有喜", "饥了", "得劲", "不得劲"}


def misheard_terms(text: str) -> list[tuple[str, str, str]]:
    """(as written, dialect word, Mandarin) where the recognizer wrote other characters with the
    same sound: 冒肚 "diarrhoea" comes back as 毛肚 "tripe"."""
    exact = [t for t, _ in dialect_terms(text)]
    heard, found, used = _sounds(text), [], set()
    for term in sorted(KAIFENG_TERMS, key=len, reverse=True):
        want = [s for s, _ in _sounds(term)]
        if len(want) < 2 or term in exact or term in _NOT_BY_SOUND:
            continue
        for k in range(len(heard) - len(want) + 1):
            part = heard[k:k + len(want)]
            start, end = part[0][1], part[-1][1] + 1
            written = text[start:end]
            if ([s for s, _ in part] == want and end - start <= len(want) + 1 and not used & set(range(start, end))
                    and not re.search("[也是的几两]|^.哥|^爷", written) and (term[0] != "打" or written[0] == "打") and not any(t in written or written in t for t in exact)):
                used |= set(range(start, end))
                found.append((written, term, KAIFENG_TERMS[term]))
    return found


# Kaifeng words the recognizer turns into a different ordinary word that fits the sentence just as
# well, so no later step can notice: 屙血 "blood in the stool" was written 呕血 "vomiting blood" by two
# of three voices (docs/benchmarks.md section 17). Only the speaker knows. Repeating the same word
# would be misheard again, so each warning names another way to say it.
# (pattern in what was heard, not when this is also there, what it means as heard, the other meaning, say this instead)
_CONFUSED = (
    ("呕血", "吐|咳|嘴|口", "吐血", "屙血", "大便带血"),
    ("我血(?![压糖脂型管液小色红检化常])", "吐|咳|嘴|口", None, "屙血", "大便带血"),
    ("上午(?![0-9零一二两三四五六七八九十])", None, None, "晌午", "中午"),
    ("童年", "小时候", "小时候", "头年", "去年"),
    ("心慌", "心跳|胸|心口", None, "使哩慌", "很累"),
    ("急症", "医生|大夫|护士|急诊", "急病", "发癔症", "说梦话"),
    ("(?<=天)没[喝活]了|(?<=天)没有了", None, None, "没屙", "没有大便"),
)


def hearing_warnings(text: str) -> list[str]:
    """Mandarin sentences for the speaker about words in `text` (what was recognized) that may be wrong."""
    out = []
    for pattern, unless, means, other, say in _CONFUSED:
        m = re.search(pattern, text)
        if m and not (unless and re.search(unless, text)):
            heard = f"听到的是“{m[0]}”" + (f"（{means}）" if means else "")
            out.append(f"{heard}。如果您说的是“{other}”，请重说，改说“{say}”。")
    return out


def clinic_messages(text: str, src: str, tgt: str) -> list[dict]:
    messages = translate_messages(text, src, tgt)
    messages[0]["content"] += CLINIC
    thai = (src, tgt) == ("th", "zh")
    terms = clinic_terms(text) if thai else _find(THAI_TERMS, text)
    if terms:
        messages[0]["content"] += (f" Use these exact {'medical terms' if thai else 'words'}: "
                                   + "; ".join(f"{a}→{b}" for a, b in terms) + ".")
    return messages


# Shown to the person who spoke, so they can see what the other side is about to hear. It must
# show a wrong translation as wrong, so it must not tidy up a sentence that sounds odd.
BACK_SYSTEM = (
    "Translate the user's text into {tgt}, word for word in meaning. The reader uses your "
    "translation to find mistakes in the text, so show exactly what the text says even if it is "
    "odd, incomplete or medically wrong. Never correct it or guess what was intended. Keep a "
    "statement a statement and a question a question. Keep every body part, symptom, medicine, "
    "number, time and negation. Output ONLY the translation, with no words left in the source language."
)


# Without examples 头痛几天了？ came back as "ปวดหัวมาหลายวันแล้ว", so correct questions looked wrong
# (docs/benchmarks.md section 14). None of these sentences are in the test sets.
_BACK_EXAMPLES = {
    ("zh", "th"): (("牙疼几天了？", "ปวดฟันมากี่วันแล้ว?"), ("牙疼好几天了。", "ปวดฟันมาหลายวันแล้ว"),
                   ("左脚或右脚肿了", "เท้าซ้ายหรือเท้าขวาบวม"), ("是左脚肿还是右脚肿？", "เท้าซ้ายบวมหรือเท้าขวาบวม?"),
                   ("请把袖子卷起来吧。", "กรุณาพับแขนเสื้อขึ้น")),
    ("th", "zh"): (("ปวดฟันมากี่วันแล้วคะ", "牙疼几天了？"), ("ปวดฟันมาหลายวันแล้วค่ะ", "牙疼好几天了。"),
                   ("เท้าซ้ายหรือเท้าขวาบวมค่ะ", "左脚或右脚肿了。"), ("กรุณาพับแขนเสื้อขึ้นค่ะ", "请把袖子卷起来。")),
}


def back_messages(text: str, src: str, tgt: str) -> list[dict]:
    """`text` is a finished translation; `tgt` is the language of the person who spoke."""
    messages = [{"role": "system", "content": BACK_SYSTEM.format(tgt=LANG_NAME[tgt])}]
    for example, answer in _BACK_EXAMPLES[src, tgt]:
        messages += [{"role": "user", "content": example}, {"role": "assistant", "content": answer}]
    return messages + [{"role": "user", "content": text}]


def _glossary_clause(direction: str) -> str:
    terms = GLOSSARY.get(direction)
    if not terms:
        return ""
    pairs = "; ".join(f"{k}→{v}" for k, v in terms.items())
    return " Always use these fixed term translations: " + pairs + "."


def translate_messages(text: str, src: str, tgt: str) -> list[dict]:
    system = TRANSLATE_SYSTEM.format(tgt=LANG_NAME[tgt],
                                     glossary=_glossary_clause(f"{src}2{tgt}"))
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


def normalize_messages(text: str, dialect: str = "kaifeng") -> list[dict]:
    system = NORMALIZE_SYSTEM.format(dialect=DIALECT_NAME.get(dialect, DIALECT_NAME["zh"]),
                                     glossary=_glossary_clause("zh2zh"))
    terms = dialect_terms(text) if dialect == "kaifeng" else []
    if terms:
        system += "这句话里的方言词是这个意思，必须照此改写：" + "；".join(f"{a}＝{b}" for a, b in terms) + "。其他方言说法也照常改成普通话。"
    guesses = misheard_terms(text) if dialect == "kaifeng" else []
    if guesses:
        system += ("这句话来自语音识别，方言词常被写成同音字。" + "；".join(f"“{w}”可能是方言词“{a}”，意思是{b}" for w, a, b in guesses)
                   + "。原来的字在句子里讲不通时，就直接写成那个意思；讲得通（比如是食物、人名）就照原字，不要改。"
                     "例如“早上起来就毛肚了”写成“早上起来就拉肚子了”，而“点了一盘毛肚”不改。")
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


_ZH_QUESTION = re.compile(r"[？?吗呢]|(?<!没有)(?<!没)什么|多久|多少|哪|怎么|还是|谁|(?<![好十这那前近头后过上下])几(?!乎|天没)")


def is_question(zh: str) -> bool:
    """Whether Mandarin reads as a question. "Left or right?" can come out as the statement
    "left or right hurts", which looks the same once it is translated back to Thai."""
    return bool(_ZH_QUESTION.search(zh))


def has_wrong_script(text: str, tgt: str) -> bool:
    """True if a translation contains the OTHER language's script (exact check)."""
    if tgt == "th":
        return any(0x4E00 <= ord(c) <= 0x9FFF for c in text)
    if tgt == "zh":
        return any(0x0E00 <= ord(c) <= 0x0E7F for c in text)
    return False
