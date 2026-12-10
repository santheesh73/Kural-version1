"""What a reminder says. Templates only, in Tamil and English.

Every reminder carries the user's safe word and the same warning: Kural never sends a
link, never asks for money, a PIN or an OTP in a reminder, and never does anything by
itself. A message that breaks those rules, or lacks the safe word, is not from Kural.
"""

from __future__ import annotations

import re
from datetime import date

from kural.contracts.common import Bilingual
from kural.documents.explain import EN_MONTHS, TA_MONTHS

WARNING = Bilingual(
    ta=(
        "குரல் நினைவூட்டலில் இணைப்பு அனுப்பாது, பணமோ PIN-ஓ OTP-யோ கேட்காது. பார்க்க வேண்டுமானால் குரலிடம் கேளுங்கள்."
    ),
    en=(
        "A Kural reminder never has a link and never asks for money, a PIN or an OTP. "
        "Ask Kural if you'd like it checked."
    ),
)

# What a reminder is about: a skill's title or a document type. Never a value from
# the source (an amount or a number), so nothing personal rides in the reminder.
DOC_WHAT = {
    "bill": Bilingual(ta="உங்கள் பில்", en="Your bill"),
    "result": Bilingual(ta="உங்கள் தேர்வு முடிவு", en="Your result"),
    "notice": Bilingual(ta="உங்கள் அறிவிப்பு", en="Your notice"),
    "letter": Bilingual(ta="உங்கள் கடிதம்", en="Your letter"),
    "other": Bilingual(ta="உங்கள் ஆவணம்", en="Your document"),
}


# A skill title is written by a skill author (and, from Phase 8, by volunteers). It goes
# into a message that must never carry a link or a number someone could act on, so it is
# cleaned here, not trusted: links, e-mail addresses and "www." hosts
# are dropped, and so is every number (a reminder may only say the due date), and it is
# cut to a short label.
_LINKISH = re.compile(
    r"(?i)\b(?:https?://|www\.)\S*|\S+@\S+|\b[\w-]+\.(?:com|in|org|net|gov|io|co|me|ly)\b\S*"
)
# \d is Unicode-aware: Tamil digits too. "1234.50" goes whole, not leaving ".50".
_NUMBER = re.compile(r"\d+(?:[.,/:-]\d+)*")
WHAT_MAX = 60


def _clean(v: str, fallback: str) -> str:
    v = _NUMBER.sub("", _LINKISH.sub("", v))
    v = " ".join(v.split()).strip(" .,:;-")
    return v[:WHAT_MAX].rstrip() or fallback


def safe_what(title: Bilingual) -> Bilingual:
    """A skill title made safe to put in a reminder."""
    return Bilingual(ta=_clean(title.ta, "உங்கள் வேலை"), en=_clean(title.en, "Your task"))


def spoken_date(d: date, lang: str) -> str:
    month = (TA_MONTHS if lang == "ta" else EN_MONTHS)[d.month - 1]
    return f"{d.day} {month} {d.year}"


def _when(days_before: int, lang: str) -> str:
    if lang == "ta":
        return "அன்றே" if days_before == 0 else f"{days_before} நாள் முன்பு"
    if days_before == 0:
        return "on the day"
    return f"{days_before} day{'s' if days_before != 1 else ''} before"


def offer(what: Bilingual, due: date, days_before: int) -> Bilingual:
    """The yes/no question after a due date is read out."""
    return Bilingual(
        ta=(
            f"{what.ta}: கடைசி தேதி {spoken_date(due, 'ta')}. "
            f"{_when(days_before, 'ta')} உங்களுக்கு நினைவூட்டட்டுமா?"
        ),
        en=(
            f"{what.en}: due on {spoken_date(due, 'en')}. "
            f"Shall I remind you {_when(days_before, 'en')}?"
        ),
    )


def created(due: date, days_before: int) -> Bilingual:
    ta_when = "கடைசி தேதி அன்றே" if days_before == 0 else f"கடைசி தேதிக்கு {days_before} நாள் முன்பு"
    en_when = (
        "on the due date"
        if days_before == 0
        else f"{days_before} day{'s' if days_before != 1 else ''} before the due date"
    )
    return Bilingual(
        ta=(
            f"சரி. {ta_when} ({spoken_date(due, 'ta')}) நினைவூட்டுவேன். "
            'நிறுத்த "நினைவூட்டல்களை நிறுத்து" என்று சொல்லுங்கள்.'
        ),
        en=(
            f"Done. I'll remind you {en_when}, {spoken_date(due, 'en')}. "
            'Say "stop reminders" to stop them.'
        ),
    )


def reminder(safe_word: str, what: Bilingual, due: date, lang: str) -> str:
    if lang == "ta":
        return (
            f"குரல் நினைவூட்டல். உங்கள் பாதுகாப்புச் சொல்: {safe_word}. "
            f"{what.ta}: கடைசி தேதி {spoken_date(due, 'ta')}. {WARNING.ta}"
        )
    return (
        f"Kural reminder. Your safe word: {safe_word}. "
        f"{what.en}: due on {spoken_date(due, 'en')}. {WARNING.en}"
    )


def digest(safe_word: str, items: list[tuple[Bilingual, date]], lang: str) -> str:
    if lang == "ta":
        lines = "; ".join(f"{w.ta}, {spoken_date(d, 'ta')}" for w, d in items)
        return (
            f"குரல் வார நினைவூட்டல். உங்கள் பாதுகாப்புச் சொல்: {safe_word}. "
            f"வரும் கடைசி தேதிகள்: {lines}. {WARNING.ta}"
        )
    lines = "; ".join(f"{w.en}, {spoken_date(d, 'en')}" for w, d in items)
    return f"Kural weekly reminder. Your safe word: {safe_word}. Coming up: {lines}. {WARNING.en}"
