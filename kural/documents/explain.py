"""Template-only explanations of a document's grounded fields (D2), and the grounding
validator that every spoken document or explore text goes through.

Every number, date and id that is said comes from an extracted field and is inserted by
template: nothing is generated. Ids are said by their last 4 digits only. A field the
OCR was unsure of, or a label that appeared twice with different values, is said as
"I'm not sure" and offered for the helper to check.
"""

from __future__ import annotations

import calendar
import re
from datetime import date

from kural.contracts.common import Bilingual
from kural.documents.fields import Fact, Facts
from kural.executor.extractors import TAMIL_MONTHS
from kural.guard.readback import digits_spoken
from kural.voice.numbers import amount_words

UNSURE_BELOW = 0.80

TA_MONTHS = list(TAMIL_MONTHS)  # January..December, the same names the parsers read
EN_MONTHS = list(calendar.month_name)[1:]

DOC_TYPES: dict[str, Bilingual] = {
    "bill": Bilingual(ta="இது ஒரு பில் போல் தெரிகிறது.", en="This looks like a bill."),
    "result": Bilingual(
        ta="இது ஒரு தேர்வு முடிவு போல் தெரிகிறது.", en="This looks like an exam result."
    ),
    "notice": Bilingual(ta="இது ஒரு அறிவிப்பு போல் தெரிகிறது.", en="This looks like a notice."),
    "letter": Bilingual(ta="இது ஒரு கடிதம் போல் தெரிகிறது.", en="This looks like a letter."),
    "other": Bilingual(ta="இந்த ஆவணத்தைப் படித்தேன்.", en="I've read this document."),
}
LABELS: dict[str, Bilingual] = {
    "amount_due": Bilingual(ta="செலுத்த வேண்டிய தொகை", en="Amount due"),
    "due_date": Bilingual(ta="கடைசி தேதி", en="Due date"),
    "bill_date": Bilingual(ta="பில் தேதி", en="Bill date"),
    "consumer_number": Bilingual(ta="சேவை எண்", en="Consumer number"),
    "bill_number": Bilingual(ta="பில் எண்", en="Bill number"),
    "register_number": Bilingual(ta="பதிவு எண்", en="Register number"),
    "reference_number": Bilingual(ta="குறிப்பு எண்", en="Reference number"),
    "total_marks": Bilingual(ta="மொத்த மதிப்பெண்", en="Total marks"),
    "result": Bilingual(ta="முடிவு", en="Result"),
    "letter_date": Bilingual(ta="தேதி", en="Date"),
}
# Read out in this order; anything else found is listed in the app, not said.
SPOKEN_ORDER = (
    "amount_due",
    "due_date",
    "result",
    "total_marks",
    "consumer_number",
    "register_number",
    "bill_number",
    "reference_number",
    "bill_date",
    "letter_date",
)
NOTHING = Bilingual(
    ta="இதில் உறுதியான தொகையோ தேதியோ எனக்குக் கிடைக்கவில்லை.",
    en="I couldn't find an amount or a date I'm sure of.",
)
CHECK = Bilingual(
    ta="சந்தேகமான இடங்களை உங்கள் உதவியாளரிடம் சரிபார்க்கச் சொல்லலாம்.",
    en="You can ask your helper to check the parts I'm not sure of.",
)


def spoken_value(f: Fact, lang: str) -> str:
    if f.type == "amount":
        return amount_words(f.value, lang)
    if f.type == "date":
        d = date.fromisoformat(f.value)
        month = (TA_MONTHS if lang == "ta" else EN_MONTHS)[d.month - 1]
        return f"{d.day} {month} {d.year}"
    if f.type == "id":
        tail = "".join(c for c in f.value if c.isdigit())[-4:]
        lead = "என்று முடியும்" if lang == "ta" else "ending"
        spoken = digits_spoken(tail, lang)
        return f"{spoken} {lead}" if lang == "ta" else f"{lead} {spoken}"
    if f.type == "score":
        got, out_of = f.value.split("/")
        return f"{got} / {out_of}" if lang == "en" else f"{out_of}-க்கு {got}"
    if f.type == "result":
        return {"pass": ("தேர்ச்சி", "pass"), "fail": ("தேர்ச்சி இல்லை", "not passed")}[f.value][
            lang != "ta"
        ]
    raise ValueError(f.type)


def masked(f: Fact) -> str:
    """What the app shows for a field: ids by last 4 only."""
    if f.type == "id":
        digits = "".join(c for c in f.value if c.isdigit())
        return f"••••{digits[-4:]}"
    return f.value


def _sentence(f: Fact, facts: Facts, lang: str) -> str:
    label = LABELS[f.name].ta if lang == "ta" else LABELS[f.name].en
    others = facts.conflicts.get(f.name)
    if others:
        joined = (" அல்லது " if lang == "ta" else ", or ").join(
            dict.fromkeys(spoken_value(o, lang) for o in others)
        )
        if lang == "ta":
            return f"{label}: வெவ்வேறு மதிப்புகள் உள்ளன, {joined}. காகிதத்தைச் சரிபாருங்கள்."
        return f"{label}: I found different values, {joined}. Please check the paper."
    value = spoken_value(f, lang)
    if f.confidence < UNSURE_BELOW:
        if lang == "ta":
            return f"{label}: உறுதியாகத் தெரியவில்லை, {value} போல் தெரிகிறது."
        return f"{label}: I'm not sure, it looks like {value}."
    return f"{label}: {value}."


def unsure(facts: Facts) -> bool:
    return bool(facts.conflicts) or any(f.confidence < UNSURE_BELOW for f in facts.fields)


def explain(facts: Facts) -> Bilingual:
    by = {f.name: f for f in facts.fields}
    order = [by[n] for n in SPOKEN_ORDER if n in by]
    parts: dict[str, list[str]] = {"ta": [], "en": []}
    for lang in ("ta", "en"):
        intro = DOC_TYPES.get(facts.doc_type, DOC_TYPES["other"])
        parts[lang].append(intro.ta if lang == "ta" else intro.en)
        if not order:
            parts[lang].append(NOTHING.ta if lang == "ta" else NOTHING.en)
        parts[lang] += [_sentence(f, facts, lang) for f in order]
        if unsure(facts):
            parts[lang].append(CHECK.ta if lang == "ta" else CHECK.en)
    out = Bilingual(ta=" ".join(parts["ta"]), en=" ".join(parts["en"]))
    check_grounded(out.ta, facts)
    check_grounded(out.en, facts)
    return out


# ------------------------------------------------------------------ grounding

_DIGITS = re.compile(r"\d+")


class UngroundedError(ValueError):
    """Spoken text carries a number that no extracted field supports."""


def grounded_numbers(facts: Facts) -> set[str]:
    allowed: set[str] = set()
    every = list(facts.fields) + [f for fs in facts.conflicts.values() for f in fs]
    for f in every:
        allowed |= set(_DIGITS.findall(f.value))
        if f.type == "id":
            digits = "".join(c for c in f.value if c.isdigit())
            allowed.add(digits[-4:])
        if f.type == "amount":
            rupees, _, paise = f.value.partition(".")
            allowed |= {rupees, paise, paise.lstrip("0") or "0"}
        if f.type == "date":
            d = date.fromisoformat(f.value)
            allowed |= {str(d.day), str(d.month), str(d.year)}
    return allowed


def check_grounded(text: str, facts: Facts) -> None:
    """Every digit run in ``text`` must be (part of) an extracted field's value.

    Used on every explanation, and on any summary text (an optional LLM summary, explore
    mode). A number that isn't grounded is refused, never rewritten.
    """
    allowed = grounded_numbers(facts)
    for run in _DIGITS.findall(text.replace(",", "")):
        if run not in allowed and run.lstrip("0") not in allowed:
            raise UngroundedError("ungrounded number")
