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
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


def has_wrong_script(text: str, tgt: str) -> bool:
    """True if a translation contains the OTHER language's script (exact check)."""
    if tgt == "th":
        return any(0x4E00 <= ord(c) <= 0x9FFF for c in text)
    if tgt == "zh":
        return any(0x0E00 <= ord(c) <= 0x0E7F for c in text)
    return False
