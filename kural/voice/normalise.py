"""Transcript normaliser: what STT hears -> what the planner/confirm matcher reads.

* Unicode NFC, whitespace collapsed, Latin lower-cased.
* Tamil numerals (௦-௯) -> ASCII digits.
* Number words in Tamil, English and Tanglish -> digits, including "double four" -> 44
  and "triple zero" -> 000. A run of single digits is joined ("nine eight seven" ->
  987: how people read out phone and consumer numbers). A run with tens or multipliers
  is read as a cardinal ("one thousand two hundred" -> 1200).
* Common Tanglish words -> Tamil script (aama -> ஆமா, illa -> இல்லை, sari -> சரி), so
  the deterministic confirm matcher sees one spelling.

Pure function: no I/O, no logging (transcripts are personal data).
"""

from __future__ import annotations

import re
import unicodedata

from kural.core.languages import EXTRA, catalogue, is_available

# Native numerals -> ASCII digits: Tamil, Malayalam, Telugu, Kannada. Numerals are
# unambiguous, so this needs no review; number *words* in ml/te/kn are added below only
# once that language is reviewed (kural/core/languages.py).
_TA_NUMERALS = str.maketrans(
    "௦௧௨௩௪௫௬௭௮௯൦൧൨൩൪൫൬൭൮൯౦౧౨౩౪౫౬౭౮౯೦೧೨೩೪೫೬೭೮೯",
    "0123456789" * 4,
)
# Public name: Indic numerals (ta/ml/te/kn) → ASCII digits.
NUMERALS = _TA_NUMERALS

DIGIT_WORDS: dict[str, int] = {
    # English
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
    # Tamil (formal + spoken)
    "பூஜ்யம்": 0, "பூஜ்ஜியம்": 0, "சைபர்": 0, "சுழியம்": 0,
    "ஒன்று": 1, "ஒண்ணு": 1, "ஒன்னு": 1,
    "இரண்டு": 2, "ரெண்டு": 2, "இரெண்டு": 2,
    "மூன்று": 3, "மூணு": 3,
    "நான்கு": 4, "நாலு": 4,
    "ஐந்து": 5, "அஞ்சு": 5,
    "ஆறு": 6,
    "ஏழு": 7,
    "எட்டு": 8,
    "ஒன்பது": 9, "ஒம்போது": 9,
    # Tanglish
    "poojyam": 0, "sunnam": 0, "onnu": 1, "ondru": 1, "rendu": 2, "irandu": 2,
    "moonu": 3, "munu": 3, "naalu": 4, "nalu": 4, "anju": 5, "ainthu": 5,
    "aaru": 6, "aru": 6, "ezhu": 7, "elu": 7, "ettu": 8, "onbathu": 9, "ombodhu": 9,
    "onbadhu": 9,
}  # fmt: skip

TEENS_TENS: dict[str, int] = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
    "பத்து": 10, "இருபது": 20, "முப்பது": 30, "நாற்பது": 40, "ஐம்பது": 50,
    "அறுபது": 60, "எழுபது": 70, "எண்பது": 80, "தொண்ணூறு": 90,
    "pathu": 10,
}  # fmt: skip

MULTIPLIERS: dict[str, int] = {
    "hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000,
    "crore": 10_000_000, "crores": 10_000_000,
    "நூறு": 100, "ஆயிரம்": 1000, "லட்சம்": 100_000, "கோடி": 10_000_000,
}  # fmt: skip

# Digit words of Malayalam/Telugu/Kannada, only for reviewed languages: a mis-parsed
# number in a transcript would end up in a read-back.
for _lang in EXTRA:
    if is_available(_lang):
        DIGIT_WORDS.update({w: i for i, w in enumerate(catalogue(_lang).digits)})

REPEATERS: dict[str, int] = {
    "double": 2, "triple": 3,
    "டபுள்": 2, "டபிள்": 2, "ட்ரிபிள்": 3, "டிரிபிள்": 3,
    "dabul": 2, "tribul": 3,
}  # fmt: skip

TANGLISH: dict[str, str] = {
    "aama": "ஆமா", "aamaa": "ஆமா", "aam": "ஆம்", "aamam": "ஆமாம்", "aamaam": "ஆமாம்",
    "sari": "சரி", "seri": "சரி",
    "illa": "இல்லை", "illai": "இல்லை", "ille": "இல்லை",
    "vendaam": "வேண்டாம்", "vendam": "வேண்டாம்", "venaam": "வேண்டாம்", "venam": "வேண்டாம்",
}  # fmt: skip

_SPACE = re.compile(r"\s+")
_TOKEN = re.compile(
    r"\d+(?:[.,]\d+)*|[\w\u0B80-\u0BFF\u0C00-\u0D7F]+|[^\w\s\u0B80-\u0BFF\u0C00-\u0D7F]",
    re.UNICODE,
)


def _is_num_token(tok: str) -> bool:
    return (
        tok.isdigit()
        or tok in DIGIT_WORDS
        or tok in TEENS_TENS
        or tok in MULTIPLIERS
        or tok in REPEATERS
    )


def _cardinal(tokens: list[str]) -> int | None:
    """English/Tamil cardinal with Indian multipliers. None if it doesn't parse."""
    total, current = 0, 0
    for t in tokens:
        if t in DIGIT_WORDS:
            current += DIGIT_WORDS[t]
        elif t in TEENS_TENS:
            current += TEENS_TENS[t]
        elif t.isdigit():
            current += int(t)
        elif t in MULTIPLIERS:
            m = MULTIPLIERS[t]
            if m == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * m
                current = 0
        else:
            return None
    return total + current


def _digits(tokens: list[str]) -> str | None:
    """Digit-by-digit reading with double/triple. None if a token doesn't fit."""
    out: list[str] = []
    repeat = 1
    for t in tokens:
        if t in REPEATERS:
            repeat = REPEATERS[t]
            continue
        if t in DIGIT_WORDS:
            piece = str(DIGIT_WORDS[t])
        elif t.isdigit():
            piece = t
        else:
            return None
        out.append(piece[0] * repeat + piece[1:] if repeat > 1 else piece)
        repeat = 1
    if repeat > 1:
        return None  # dangling "double"
    return "".join(out)


def _convert_run(run: list[str]) -> str:
    cardinal = any(t in TEENS_TENS or t in MULTIPLIERS for t in run)
    if cardinal and not any(t in REPEATERS for t in run):
        n = _cardinal(run)
        if n is not None:
            return str(n)
    d = _digits(run)
    if d is not None:
        return d
    return " ".join(run)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_TA_NUMERALS)
    text = _SPACE.sub(" ", text).strip()
    tokens = [t.lower() if t.isascii() else t for t in _TOKEN.findall(text)]
    tokens = [TANGLISH.get(t, t) for t in tokens]
    # "oh" only counts as zero inside a run of other digits ("nine oh one").
    out: list[str] = []
    i = 0
    while i < len(tokens):
        if _is_num_token(tokens[i]):
            j = i
            while j < len(tokens) and (_is_num_token(tokens[j]) or tokens[j] in ("-", ",")):
                j += 1
            run = [t for t in tokens[i:j] if t not in ("-", ",")]
            # A lone "oh"/"one" is usually a word ("this one"), not a number.
            # Digits the STT already wrote stay as written ("15 12 2026" is a date, not
            # one number); only spoken number words are converted and joined.
            if (
                run in (["oh"], ["one"])
                or all(t in REPEATERS for t in run)
                or all(t.isdigit() for t in run)
            ):
                out.extend(tokens[i:j])
            else:
                out.append(_convert_run(run))
            i = j
        else:
            out.append(tokens[i])
            i += 1
    return _join(out)


def _join(tokens: list[str]) -> str:
    s = ""
    for t in tokens:
        punct = len(t) == 1 and not t.isalnum() and t not in "(₹"
        if s and not punct and not s.endswith(("₹", "(")):
            s += " "
        s += t
    return s
