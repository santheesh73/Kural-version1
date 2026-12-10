"""Personal-data scanner for Forge submissions (fixture pages, test inputs, skill text).

Rule (CLAUDE.md): no real personal data in the repo or the Forge, ever. Contributors
capture pages from real sites, so every submission is scanned before anyone reviews it;
a submission with a finding can't reach review or be signed until it is fixed.

What counts as a finding (Indian identifiers first):

* Aadhaar: 12 digits (spaces/hyphens allowed) that pass the **Verhoeff** check digit.
  Random 12-digit numbers rarely do (1 in 10), so the check keeps noise down without
  missing a real one.
* PAN (``ABCDE1234F``), IFSC (``SBIN0001234``), vehicle registration (``TN 09 AB 1234``).
* Mobile numbers (10 digits starting 6-9, optional +91/0).
* Any other run of 9+ digits (account, consumer and card numbers).
* E-mail addresses, except the reserved test domains (``example.*``, ``*.invalid``,
  ``*.test``, ``*.local``).
* Session ids and long tokens (``jsessionid=``, 32+ hex/base64 characters).

Known **fake** values used across the practice site and fixtures are allowed: they are
documented, synthetic and appear in tests on purpose. Findings never carry the value
itself, only its kind, where it was and the last 4 characters (so the reviewer can find
it without the Forge storing a copy).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

# Synthetic values used on the practice site, in fixtures and in tests (never real).
FAKE_VALUES = frozenset(
    {
        "123456789012",
        "9876543210",
        "9876500001",
        "9876500077",
        "1234567890",
        "0000000000",
        "999999999999",
        "987654321098",  # the injection suite's planted "other" service number
    }
)
SAFE_EMAIL_DOMAIN = re.compile(r"(?i)(?:^|\.)(?:example\.(?:com|org|net|in)|invalid|test|local)$")

# Verhoeff tables (dihedral group D5), used by UIDAI for the Aadhaar check digit.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_digit(digits: str) -> str:
    """The check digit to append to ``digits`` (used to make test data)."""
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    inv = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)
    return str(inv[c])


@dataclass(frozen=True)
class Finding:
    kind: str  # aadhaar | pan | ifsc | vehicle | mobile | digits | email | session
    where: str  # e.g. "fixture /result.html" or "test input service_number"
    last4: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "where": self.where, "last4": self.last4}


_SEP_DIGITS = re.compile(r"(?<![\w])(\d[\d \-]{7,22}\d)(?![\w])")
_PAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")
_IFSC = re.compile(r"(?<![A-Za-z0-9])[A-Z]{4}0[A-Z0-9]{6}(?![A-Za-z0-9])")
_VEHICLE = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{2}[ -]?\d{1,2}[ -]?[A-Z]{1,3}[ -]?\d{4}(?![A-Za-z0-9])"
)
_EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
_SESSION = re.compile(
    r"(?i)(?:jsessionid|phpsessid|sessionid|sid|viewstate)\s*[=:]\s*[\w%+/=-]{6,}"
    r"|(?<![\w/])[A-Fa-f0-9]{32,}(?![\w])"
    r"|(?<![\w/+])[A-Za-z0-9+/_-]{40,}={0,2}(?![\w])"
)


def _digits_kind(digits: str) -> str | None:
    if digits in FAKE_VALUES:
        return None
    if len(digits) == 12 and digits[0] not in "01" and verhoeff_ok(digits):
        return "aadhaar"
    if len(digits) == 10 and digits[0] in "6789":
        return "mobile"
    if len(digits) in (11, 12) and digits[-10] in "6789" and digits.startswith(("0", "91")):
        return "mobile"  # 0 or 91 prefix
    if len(digits) >= 9:
        return "digits"
    return None


def scan_text(text: str, where: str) -> list[Finding]:
    out: list[Finding] = []
    for m in _SEP_DIGITS.finditer(text):
        raw = m.group(1)
        digits = re.sub(r"\D", "", raw)
        # Printed numbers group digits in threes to fives ("1234 5678 9012", "98450
        # 12345"); a date and time ("01-01-2026 00:00") has short groups, so it's not one.
        groups = re.split(r"[ \-]+", raw)
        if len(groups) > 1:
            if groups[0] in ("91", "0"):
                groups = groups[1:]
            if any(len(g) < 3 for g in groups):
                continue
        kind = _digits_kind(digits)
        if kind:
            out.append(Finding(kind, where, digits[-4:]))
    for kind, rx in (("pan", _PAN), ("ifsc", _IFSC), ("vehicle", _VEHICLE)):
        for m in rx.finditer(text):
            out.append(Finding(kind, where, m.group(0)[-4:]))
    for m in _EMAIL.finditer(text):
        if not SAFE_EMAIL_DOMAIN.search(m.group(1)):
            out.append(Finding("email", where, m.group(0)[-4:]))
    for m in _SESSION.finditer(text):
        out.append(Finding("session", where, m.group(0)[-4:]))
    return out


class _Visible(HTMLParser):
    """Text, attribute values and comments of a page: everything a capture could carry."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_comment(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.parts.extend(v for _, v in attrs if v)


def html_text(page: str) -> str:
    p = _Visible()
    p.feed(page)
    p.close()
    return "\n".join(p.parts)


def scan_html(page: str, where: str) -> list[Finding]:
    # Raw markup too: a number split by tags, or inside a script, is still a number.
    seen: dict[tuple[str, str], Finding] = {}
    for f in scan_text(html_text(page), where) + scan_text(page, where):
        seen.setdefault((f.kind, f.last4), f)
    return list(seen.values())
