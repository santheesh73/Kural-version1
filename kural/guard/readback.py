"""Read-back text built only from the skill + resolved values (no LLM).

Numbers are spoken digit by digit; PII is spoken as last4 only.
"""

from __future__ import annotations

from collections.abc import Mapping

from kural.contracts.common import Bilingual
from kural.contracts.skill import Skill, SlotSpec
from kural.core.redaction import last4

_TA_DIGITS = ["பூஜ்யம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"]
_EN_DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def digits_spoken(value: str, lang: str) -> str:
    table = _TA_DIGITS if lang == "ta" else _EN_DIGITS
    return " ".join(table[int(c)] if c.isdigit() else c for c in value if not c.isspace())


def spoken_value(spec: SlotSpec, value: str, lang: str) -> str:
    if spec.pii or spec.speak_as == "last4":
        tail = last4(value)
        prefix = "கடைசி நான்கு இலக்கங்கள்" if lang == "ta" else "ending in"
        return f"{prefix} {digits_spoken(tail, lang)}"
    if spec.speak_as == "digits" or spec.type == "digits":
        return digits_spoken(value, lang)
    return value


def masked_value(spec: SlotSpec, value: str) -> str:
    if spec.pii or spec.speak_as == "last4":
        return "••••" + last4(value)
    return value


def build_readback(skill: Skill, step_id: str, values: Mapping[str, str]) -> Bilingual:
    parts: dict[str, list[str]] = {"ta": [], "en": []}
    for name, value in sorted(values.items()):
        spec = skill.slots[name]
        for lang in ("ta", "en"):
            parts[lang].append(f"{name.replace('_', ' ')}: {spoken_value(spec, value, lang)}")
    ta_details = "; ".join(parts["ta"])
    en_details = "; ".join(parts["en"])
    return Bilingual(
        ta=f"{skill.title.ta}. {ta_details}. சமர்ப்பிக்கலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en=f"{skill.title.en}. {en_details}. Shall I submit? Say yes or no.",
    )


def helper_summary(skill: Skill, values: Mapping[str, str]) -> Bilingual:
    """What the helper sees before approving: title + values masked (last 4 only)."""
    details = "; ".join(
        f"{name.replace('_', ' ')}: {masked_value(skill.slots[name], v)}"
        for name, v in sorted(values.items())
    )
    return Bilingual(
        ta=f"{skill.title.ta}" + (f". {details}" if details else ""),
        en=f"{skill.title.en}" + (f". {details}" if details else ""),
    )
