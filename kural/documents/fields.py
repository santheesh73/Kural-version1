"""Typed, grounded fields from a document's words.

Only labelled values are taken ("Amount due: ₹1,234.50"), each through the same typed
parsers as page extracts (``kural.executor.extractors``), and each keeps the page and box
it came from. Free text is never kept, so instructions planted in a document have
nothing to ride on. A label found twice with different values is a *conflict*: both are
kept and the explanation says it isn't sure (a planted "Amount due" can't silently win).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from kural.documents.extract import Word
from kural.executor.extractors import ExtractError, parse_currency, parse_date

FieldType = str  # "amount" | "date" | "id" | "score" | "result"

# (name, type, label pattern). Order matters: specific labels first.
RULES: tuple[tuple[str, FieldType, str], ...] = (
    (
        "amount_due",
        "amount",
        r"amount\s*(?:due|payable)|net\s*payable|total\s*(?:amount\s*)?due|bill\s*amount|செலுத்த\s*வேண்டிய\s*தொகை",
    ),
    (
        "due_date",
        "date",
        r"due\s*date|last\s*date(?:\s*(?:to|for)\s*pay(?:ment)?)?|pay\s*by|கடைசி\s*(?:தேதி|நாள்)",
    ),
    ("bill_date", "date", r"bill\s*date|date\s*of\s*issue|issue\s*date|பில்\s*தேதி"),
    ("consumer_number", "id", r"(?:consumer|service|connection)\s*(?:no\.?|number)|சேவை\s*எண்"),
    ("bill_number", "id", r"bill\s*(?:no\.?|number)"),
    ("register_number", "id", r"(?:register|reg\.?|roll)\s*(?:no\.?|number)|பதிவு\s*எண்"),
    ("reference_number", "id", r"(?:ref\.?|reference)\s*(?:no\.?|number)"),
    ("total_marks", "score", r"total\s*marks|grand\s*total|மொத்த\s*மதிப்பெண்"),
    ("result", "result", r"result|முடிவு"),
    ("letter_date", "date", r"^date"),
)
_RULES = [(n, t, re.compile(rf"(?i)(?:{p})\s*[:\-–]?\s*")) for n, t, p in RULES]

_AMOUNT = re.compile(
    r"(?i)(?:₹|rs\.?|inr)?\s*(\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9/-]{3,24}")
_SCORE = re.compile(r"(\d{1,4})\s*/\s*(\d{1,4})")
_RESULTS = {
    "pass": "pass",
    "passed": "pass",
    "தேர்ச்சி": "pass",
    "fail": "fail",
    "failed": "fail",
    "தோல்வி": "fail",
}


@dataclass(frozen=True)
class Fact:
    name: str
    type: FieldType
    value: str  # canonical: "1234.50", "2026-12-18", "0412345678", "456/500", "pass"
    page: int
    bbox: tuple[float, float, float, float]
    confidence: float


@dataclass
class Facts:
    fields: list[Fact] = field(default_factory=list)
    conflicts: dict[str, list[Fact]] = field(default_factory=dict)
    doc_type: str = "other"


@dataclass(frozen=True)
class Line:
    page: int
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def lines_of(words: list[Word]) -> list[Line]:
    """Group words into reading lines: Tesseract's own lines for OCR'd text (they follow
    a tilted photo); otherwise same page and overlapping vertical centre."""
    out: list[Line] = []
    for page in sorted({w.page for w in words}):
        ocr: dict[int, list[Word]] = {}
        for w in words:
            if w.page == page and w.line >= 0:
                ocr.setdefault(w.line, []).append(w)
        rows: list[list[Word]] = list(ocr.values())
        rows.sort(key=lambda r: min(w.y0 for w in r))
        placed = len(rows)
        for w in sorted(
            (w for w in words if w.page == page and w.line < 0), key=lambda w: (w.y0, w.x0)
        ):
            mid, h = (w.y0 + w.y1) / 2, max(w.y1 - w.y0, 1e-6)
            for row in rows[placed:]:
                r = row[0]
                if abs((r.y0 + r.y1) / 2 - mid) < 0.6 * max(h, r.y1 - r.y0):
                    row.append(w)
                    break
            else:
                rows.append([w])
        out += [Line(page, tuple(sorted(r, key=lambda w: w.x0))) for r in rows]
    return out


def _parse(kind: FieldType, text: str) -> str | None:
    t = unicodedata.normalize("NFC", text).strip()
    try:
        if kind == "amount":
            m = _AMOUNT.match(t)
            return parse_currency(m.group(1)) if m else None
        if kind == "date":
            try:
                return parse_date(t[:40])
            except (ExtractError, ValueError):
                # OCR splits a date the same way ("02/12/20 26"): join two digit tokens.
                toks = t.split()[:2]
                if len(toks) == 2 and all(re.fullmatch(r"[0-9/.-]+", x) for x in toks):
                    return parse_date("".join(toks))
                raise
        if kind == "id":
            # OCR splits ids ("WB/778 1/2026"): join up to 3 leading id-like tokens. The
            # low OCR confidence of such a line still makes it an "I'm not sure".
            toks = []
            for tok in t.split()[:3]:
                if not re.fullmatch(r"[A-Za-z0-9/-]+", tok):
                    break
                toks.append(tok)
            m = _ID.fullmatch("".join(toks)) if toks else None
            # An id needs digits; "Number: Pending" is not one.
            return m.group().upper() if m and sum(c.isdigit() for c in m.group()) >= 4 else None
        if kind == "score":
            m = _SCORE.match(t)
            if m and int(m.group(1)) <= int(m.group(2)):
                return f"{int(m.group(1))}/{int(m.group(2))}"
            return None
        if kind == "result":
            first = t.split()[0].strip(".:").casefold() if t.split() else ""
            return _RESULTS.get(first)
    except (ExtractError, ValueError):
        return None
    return None


def _words_for(line: Line, start: int) -> list[Word]:
    """The words whose characters start at or after ``start`` in ``line.text``."""
    out, pos = [], 0
    for w in line.words:
        if pos + len(w.text) > start:
            out.append(w)
        pos += len(w.text) + 1
    return out


def _box(words: list[Word]) -> tuple[float, float, float, float]:
    return (
        round(min(w.x0 for w in words), 4),
        round(min(w.y0 for w in words), 4),
        round(max(w.x1 for w in words), 4),
        round(max(w.y1 for w in words), 4),
    )


def extract_facts(words: list[Word]) -> Facts:
    found: dict[str, list[Fact]] = {}
    lines = lines_of(words)
    for i, line in enumerate(lines):
        text = line.text
        taken: list[tuple[int, int]] = []  # label spans already used on this line
        for name, kind, rx in _RULES:
            m = rx.search(text)
            if m is None or (name == "letter_date" and m.start() != 0):
                continue
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue  # this label is inside one already read ("Due Date" vs "Date")
            rest, src = text[m.end() :], line
            value = _parse(kind, rest) if rest.strip() else None
            if value is None and not rest.strip() and i + 1 < len(lines):
                # The value is on the next line ("Amount due" / "₹1,234.50").
                nxt = lines[i + 1]
                value, rest, src = _parse(kind, nxt.text), nxt.text, nxt
            if value is None:
                continue
            used = _words_for(src, len(src.text) - len(rest)) if src is line else list(src.words)
            used = used or list(src.words)
            fact = Fact(name, kind, value, line.page, _box(used), min(w.conf for w in used))
            found.setdefault(name, []).append(fact)
            taken.append((m.start(), m.end()))
    facts = Facts()
    for name, items in found.items():
        if len({f.value for f in items}) > 1:
            facts.conflicts[name] = items
        facts.fields.append(min(items, key=lambda f: (f.page, f.bbox[1])))
    facts.doc_type = classify(facts, " ".join(line.text for line in lines))
    return facts


def classify(facts: Facts, text: str) -> str:
    """Doc type from the fields found and a few fixed words (never a model)."""
    names = {f.name for f in facts.fields}
    low = text.casefold()
    # A salutation makes it a letter even when it mentions an amount.
    if re.search(r"(?i)\bdear\b|\bsir\b|\bmadam\b|அன்புள்ள|ஐயா", text):
        return "letter"
    if names & {"amount_due", "consumer_number", "bill_number"} or "bill" in low:
        return "bill"
    if names & {"result", "register_number", "total_marks"} or "marks" in low:
        return "result"
    if "notice" in low or "அறிவிப்பு" in text:
        return "notice"
    return "other"
