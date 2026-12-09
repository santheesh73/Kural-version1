"""Speaking numbers for elderly listeners, in Tamil and English.

* Money (₹1,234.50 / 1234.50 rupees) -> words in the Indian system
  ("one thousand two hundred thirty four rupees and fifty paise").
* Long digit runs (5+ digits: phone, consumer and reference numbers) -> digit by digit,
  because nobody can hold "ninety-eight crore..." in their head.
* "Spell out" mode reads every number digit by digit.

Tamil cardinals use the spaced combining forms ("இருபத்து ஒன்று"), which TTS reads
clearly; the fused literary forms are not needed for comprehension.
"""

from __future__ import annotations

import re

from kural.core.languages import EXTRA, TranslationUnavailableError, catalogue, is_available
from kural.guard.readback import digits_spoken

__all__ = ["amount_words", "cardinal", "digits_spoken", "prepare_for_speech", "speak_amount"]

_EN_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_EN_TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

_TA_ONES = [
    "பூஜ்யம்",
    "ஒன்று",
    "இரண்டு",
    "மூன்று",
    "நான்கு",
    "ஐந்து",
    "ஆறு",
    "ஏழு",
    "எட்டு",
    "ஒன்பது",
    "பத்து",
    "பதினொன்று",
    "பன்னிரண்டு",
    "பதின்மூன்று",
    "பதினான்கு",
    "பதினைந்து",
    "பதினாறு",
    "பதினேழு",
    "பதினெட்டு",
    "பத்தொன்பது",
]
_TA_TENS = ["_", "_", "இருபது", "முப்பது", "நாற்பது", "ஐம்பது", "அறுபது", "எழுபது", "எண்பது", "தொண்ணூறு"]
_TA_TENS_C = [
    "_",
    "_",
    "இருபத்து",
    "முப்பத்து",
    "நாற்பத்து",
    "ஐம்பத்து",
    "அறுபத்து",
    "எழுபத்து",
    "எண்பத்து",
    "தொண்ணூற்று",
]
_TA_HUNDREDS = [
    "_",
    "நூறு",
    "இருநூறு",
    "முந்நூறு",
    "நானூறு",
    "ஐநூறு",
    "அறுநூறு",
    "எழுநூறு",
    "எண்ணூறு",
    "தொள்ளாயிரம்",
]
_TA_HUNDREDS_C = [
    "_",
    "நூற்று",
    "இருநூற்று",
    "முந்நூற்று",
    "நானூற்று",
    "ஐநூற்று",
    "அறுநூற்று",
    "எழுநூற்று",
    "எண்ணூற்று",
    "தொள்ளாயிரத்து",
]


def _en_below_1000(n: int) -> list[str]:
    out: list[str] = []
    if n >= 100:
        out += [_EN_ONES[n // 100], "hundred"]
        n %= 100
    if n >= 20:
        out.append(_EN_TENS[n // 10])
        n %= 10
        if n:
            out.append(_EN_ONES[n])
    elif n:
        out.append(_EN_ONES[n])
    return out


def _ta_below_1000(n: int) -> list[str]:
    out: list[str] = []
    if n >= 100:
        h, n = divmod(n, 100)
        out.append((_TA_HUNDREDS_C if n else _TA_HUNDREDS)[h])
    if n >= 20:
        t, n = divmod(n, 10)
        out.append((_TA_TENS_C if n else _TA_TENS)[t])
        if n:
            out.append(_TA_ONES[n])
    elif n:
        out.append(_TA_ONES[n])
    return out


_SCALES = ((10_000_000, "crore", "கோடி"), (100_000, "lakh", "லட்சம்"), (1000, "thousand", "ஆயிரம்"))


def cardinal(n: int, lang: str) -> str:
    if n < 0:
        raise ValueError("negative")
    if n == 0:
        return _EN_ONES[0] if lang == "en" else _TA_ONES[0]
    words: list[str] = []
    for size, en, ta in _SCALES:
        if n >= size:
            q, n = divmod(n, size)
            # Tamil says "ஆயிரம்", not "ஒன்று ஆயிரம்", for one thousand (same for lakh/crore).
            lead = [] if (lang == "ta" and q == 1) else cardinal(q, lang).split()
            words += [*lead, en if lang == "en" else ta]
    words += _en_below_1000(n) if lang == "en" else _ta_below_1000(n)
    return " ".join(words)


def amount_words(amount: str, lang: str) -> str:
    """'1234.50' -> words. Money is a string (never float)."""
    rupees, _, paise = amount.replace(",", "").partition(".")
    r = int(rupees or "0")
    p = int((paise + "00")[:2]) if paise else 0
    if lang == "ta":
        out = f"{cardinal(r, 'ta')} ரூபாய்"
        return out + (f" {cardinal(p, 'ta')} பைசா" if p else "")
    if lang in EXTRA:
        # Malayalam/Telugu/Kannada cardinals need native review of their own; until
        # then amounts are said digit by digit, which can't be misheard as another
        # amount. Digit and currency words are reviewed-only (raises otherwise).
        cat = catalogue(lang)
        if not is_available(lang) or cat.currency_status != "reviewed":
            raise TranslationUnavailableError(f"{lang} amounts are not reviewed")
        out = f"{digits_spoken(str(r), lang)} {cat.rupees}"
        return out + (f" {digits_spoken(f'{p:02d}', lang)} {cat.paise}" if p else "")
    out = f"{cardinal(r, 'en')} rupees"
    return out + (f" and {cardinal(p, 'en')} paise" if p else "")


def speak_amount(amount: str, lang: str) -> str:
    return amount_words(amount, lang)


_MONEY = re.compile(r"₹\s?(\d[\d,]*(?:\.\d{1,2})?)")
_LONG_DIGITS = re.compile(r"\d{5,}")
_ANY_DIGITS = re.compile(r"\d+")


def prepare_for_speech(text: str, lang: str, *, spell_out: bool = False) -> str:
    """Rewrite numbers in text the way a careful human reader would say them."""
    if spell_out:
        text = _MONEY.sub(lambda m: m.group(1).replace(",", ""), text)
        return _ANY_DIGITS.sub(lambda m: ", ".join(digits_spoken(m.group(), lang).split()), text)
    text = _MONEY.sub(lambda m: amount_words(m.group(1), lang), text)
    return _LONG_DIGITS.sub(lambda m: ", ".join(digits_spoken(m.group(), lang).split()), text)
