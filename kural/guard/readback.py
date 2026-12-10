"""Read-back text built only from the skill + resolved values (no LLM).

Numbers are spoken digit by digit; PII is spoken as last4 only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from kural.contracts.common import Bilingual
from kural.contracts.skill import Skill, SlotSpec
from kural.core.languages import (
    EXTRA,
    TranslationUnavailableError,
    catalogue,
    digit_words,
    is_available,
)
from kural.core.redaction import last4

_TA_DIGITS = ["பூஜ்யம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"]
_EN_DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def _digit_table(lang: str) -> Sequence[str]:
    if lang == "ta":
        return _TA_DIGITS
    if lang in EXTRA:
        # Reviewed digit words only: raises TranslationUnavailableError for a draft.
        return digit_words(lang)
    return _EN_DIGITS


def digits_spoken(value: str, lang: str) -> str:
    table = _digit_table(lang)
    return " ".join(
        table[int(c)] if c.isascii() and c.isdigit() else c for c in value if not c.isspace()
    )


def _ending_in(lang: str) -> str:
    if lang == "ta":
        return "கடைசி நான்கு இலக்கங்கள்"
    if lang in EXTRA:
        if not is_available(lang):
            raise TranslationUnavailableError(f"{lang} read-back is not reviewed")
        return catalogue(lang).readback["ending_in"].text
    return "ending in"


_TA_PICTURE = "நீங்கள் இணைத்த படம்"
_FILE_WORDS = {
    "ta": {"pdf": "நீங்கள் இணைத்த PDF கோப்பு", "png": _TA_PICTURE, "jpeg": _TA_PICTURE},
    "en": {
        "pdf": "the PDF you attached",
        "png": "the picture you attached",
        "jpeg": "the picture you attached",
    },
}
_SKIPPED = {"ta": "தவிர்க்கப்பட்டது", "en": "skipped"}


def file_kind(value: str) -> str:
    return value.rsplit(":", 1)[-1]


def spoken_value(spec: SlotSpec, value: str, lang: str) -> str:
    if spec.type == "file":
        # Never a file name (it may be personal): what kind of file, chosen by the user.
        return _FILE_WORDS["ta" if lang == "ta" else "en"].get(file_kind(value), "")
    if value == "" and spec.optional:
        return _SKIPPED["ta" if lang == "ta" else "en"]
    if spec.pii or spec.speak_as == "last4":
        tail = last4(value)
        return f"{_ending_in(lang)} {digits_spoken(tail, lang)}"
    if spec.speak_as == "digits" or spec.type == "digits":
        return digits_spoken(value, lang)
    return value


def masked_value(spec: SlotSpec, value: str) -> str:
    if spec.type == "file":
        return f"[{file_kind(value).upper()}]"
    if spec.pii or spec.speak_as == "last4":
        return "••••" + last4(value)
    return value


def label_of(skill: Skill, name: str, lang: str) -> str:
    spec = skill.slots[name]
    if spec.label is not None:
        return spec.label.ta if lang == "ta" else spec.label.en
    return name.replace("_", " ")


def form_readback(skill: Skill, values: Mapping[str, str]) -> Bilingual:
    """The whole form, section by section, in form order: what the one form token
    covers. Built from the signed skill and the Guard's own values only."""
    assert skill.form is not None
    out: dict[str, list[str]] = {"ta": [], "en": []}
    for sec in skill.form.sections:
        for lang in ("ta", "en"):
            title = sec.title.ta if lang == "ta" else sec.title.en
            fields = "; ".join(
                f"{label_of(skill, f, lang)}: {spoken_value(skill.slots[f], values[f], lang)}"
                for f in sec.fields
            )
            out[lang].append(f"{title}: {fields}")
    return Bilingual(
        ta=f"{skill.title.ta}. "
        + ". ".join(out["ta"])
        + ". இவை அனைத்தையும் சமர்ப்பிக்கலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en=f"{skill.title.en}. "
        + ". ".join(out["en"])
        + ". Shall I submit all of this? Say yes or no.",
    )


def build_readback(skill: Skill, step_id: str, values: Mapping[str, str]) -> Bilingual:
    if skill.form is not None and skill.form.submit_step == step_id:
        return form_readback(skill, values)
    parts: dict[str, list[str]] = {"ta": [], "en": []}
    for name, value in sorted(values.items()):
        spec = skill.slots[name]
        for lang in ("ta", "en"):
            parts[lang].append(f"{label_of(skill, name, lang)}: {spoken_value(spec, value, lang)}")
    ta_details = "; ".join(parts["ta"])
    en_details = "; ".join(parts["en"])
    return Bilingual(
        ta=f"{skill.title.ta}. {ta_details}. சமர்ப்பிக்கலாமா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en=f"{skill.title.en}. {en_details}. Shall I submit? Say yes or no.",
    )


def helper_summary(skill: Skill, values: Mapping[str, str]) -> Bilingual:
    """What the helper sees before approving: title + values masked (last 4 only)."""
    names = (
        [f for sec in skill.form.sections for f in sec.fields if f in values]
        if skill.form is not None
        else sorted(values)
    )

    def details(lang: str) -> str:
        return "; ".join(
            f"{label_of(skill, n, lang)}: {masked_value(skill.slots[n], values[n])}" for n in names
        )

    ta, en = details("ta"), details("en")
    return Bilingual(
        ta=f"{skill.title.ta}" + (f". {ta}" if ta else ""),
        en=f"{skill.title.en}" + (f". {en}" if en else ""),
    )
