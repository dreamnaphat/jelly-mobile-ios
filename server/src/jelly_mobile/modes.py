"""The A/B modes (docs/requirement.md part 4) as chains of model steps.

A step is ("norm", dialect), ("tr", source, target) or, on page A,
("clinic", source, target). Same chains as
bench/pipeline.py, so its measured times apply.
"""
from __future__ import annotations

from dataclasses import dataclass

from .mt_prompts import clinic_messages, normalize_messages, translate_messages


@dataclass(frozen=True)
class Mode:
    page: str                          # who may use it
    asr_lang: str                      # language hint for Qwen3-ASR
    steps: tuple[tuple[str, ...], ...]
    target: str                        # language of the final text
    text_input: bool = False           # Thai can be transcribed on the phone and sent as text

    @property
    def confirm(self) -> bool:
        """Page A: the speaker checks the translation before it is spoken."""
        return self.page == "A"

    @property
    def spoken(self) -> str:
        return "th" if self.asr_lang == "Thai" else "zh"


_KF = ("norm", "kaifeng")
_TH_ZH, _ZH_TH = ("tr", "th", "zh"), ("tr", "zh", "th")
_TH_ZH_CLINIC, _ZH_TH_CLINIC = ("clinic", "th", "zh"), ("clinic", "zh", "th")

MODES: dict[str, Mode] = {
    "A.1": Mode("A", "Chinese", (_KF,), "zh"),
    "A.2.1": Mode("A", "Chinese", (_KF, _ZH_TH_CLINIC), "th"),
    "A.2.2": Mode("A", "Thai", (_TH_ZH_CLINIC,), "zh", text_input=True),
    "B.1": Mode("B", "Cantonese", (("norm", "cantonese"),), "zh"),
    "B.2.1": Mode("B", "Chinese", (_ZH_TH,), "th"),
    "B.2.2": Mode("B", "Thai", (_TH_ZH,), "zh", text_input=True),
    # Sermons: one utterance per segment. Cutting the continuous audio into
    # segments is Phase 4 and does not exist yet.
    "B.3.1": Mode("B", "Thai", (_TH_ZH,), "zh", text_input=True),
    "B.3.2": Mode("B", "Chinese", (_ZH_TH,), "th"),
}


def modes_for(page: str) -> list[str]:
    return [k for k, m in MODES.items() if page in (m.page, "admin")]


def messages_for(step: tuple[str, ...], text: str) -> list[dict]:
    if step[0] == "norm":
        return normalize_messages(text, step[1])
    build = clinic_messages if step[0] == "clinic" else translate_messages
    return build(text, step[1], step[2])
