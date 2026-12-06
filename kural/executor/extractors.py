"""Typed parsers for extracted page text. Page text is DATA, never instructions."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

TAMIL_MONTHS = {
    "ஜனவரி": 1,
    "பிப்ரவரி": 2,
    "மார்ச்": 3,
    "ஏப்ரல்": 4,
    "மே": 5,
    "ஜூன்": 6,
    "ஜூலை": 7,
    "ஆகஸ்ட்": 8,
    "செப்டம்பர்": 9,
    "அக்டோபர்": 10,
    "நவம்பர்": 11,
    "டிசம்பர்": 12,
}
EN_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}


class ExtractError(ValueError):
    pass


def parse_currency(text: str) -> str:
    """'₹1,234.50' / 'Rs. 1234.5' -> '1234.50' (string, never float, for money)."""
    m = re.search(r"(\d[\d,]*)(?:\.(\d{1,2}))?", text.replace(" ", ""))
    if not m:
        raise ExtractError("no currency amount")
    rupees = m.group(1).replace(",", "")
    paise = (m.group(2) or "0").ljust(2, "0")
    return f"{int(rupees)}.{paise}"


def parse_date(text: str) -> str:
    """DD/MM/YYYY, DD-MM-YYYY, '15 டிசம்பர் 2026', '15 Dec 2026' -> ISO date."""
    t = unicodedata.normalize("NFC", text).strip()
    m = re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t)
    if m:
        d, mo_, y = (int(x) for x in m.groups())
        return date(y, mo_, d).isoformat()
    m = re.search(r"(\d{1,2})\s+(\S+)\s+(\d{4})", t)
    if m:
        d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
        mo: int | None = TAMIL_MONTHS.get(mon) or EN_MONTHS.get(mon[:3].casefold())
        if mo:
            return date(y, mo, d).isoformat()
    raise ExtractError("unrecognised date")


def parse_number(text: str) -> str:
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", text)
    if not m:
        raise ExtractError("no number")
    return m.group().replace(",", "")


# Things a short status/reference never needs, but a planted instruction does: a link,
# an e-mail address, or a phone-number-sized run of digits (a vishing "call 98…").
_URL = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_DIGITS = re.compile(r"\d{6,}")


def parse_text(text: str, *, pattern: str | None = None, max_len: int = 60) -> str:
    """Whitespace-collapsed text, refused (never truncated) when it is longer than
    ``max_len``, doesn't fully match the skill's ``pattern``, or (with no pattern)
    carries a link, e-mail address or long digit run. Refusing fails the run safely
    ("I couldn't finish"), which beats reading out whatever the page planted."""
    value = " ".join(unicodedata.normalize("NFC", text).split())
    if not value:
        raise ExtractError("empty text")
    if len(value) > max_len:
        raise ExtractError("text too long")
    if _URL.search(value) or _EMAIL.search(value):
        raise ExtractError("text carries a link or address")
    if pattern is not None:
        if not re.fullmatch(pattern, value):
            raise ExtractError("text does not match the skill's pattern")
    elif _LONG_DIGITS.search(value):
        raise ExtractError("unexpected long number in text")
    return value


PARSERS = {
    "currency": parse_currency,
    "date": parse_date,
    "number": parse_number,
}


def parse_extract(kind: str, raw: str, *, pattern: str | None = None, max_len: int = 60) -> str:
    """Typed value for one extract spec. Page text is DATA: it only ever leaves here as
    a currency/date/number string or a short, checked piece of text."""
    if kind == "text":
        return parse_text(raw, pattern=pattern, max_len=max_len)
    return PARSERS[kind](raw)
