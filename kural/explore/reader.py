"""Page text → typed facts → a spoken template. Free page text is never spoken.

The same labelled-field rules and grounding check as the document reader: only values
behind a known label ("Last date: 24-12-2026") are kept, each through a typed parser, and
every number Kural says must come from one of them (``check_grounded``).
"""

from __future__ import annotations

from kural.contracts.common import Bilingual
from kural.documents.explain import check_grounded, explain
from kural.documents.extract import Word
from kural.documents.fields import Facts, extract_facts

MAX_LINES = 2000


def words_from_text(text: str, page: int = 1) -> list[Word]:
    """One OCR-style line per text line: the line id keeps label and value together."""
    words: list[Word] = []
    for n, line in enumerate(text.splitlines()[:MAX_LINES]):
        x = 0.0
        for w in line.split():
            words.append(Word(page, w, x, float(n), x + len(w), float(n) + 0.8, 1.0, line=n))
            x += len(w) + 1
    return words


def facts_from_text(text: str) -> Facts:
    return extract_facts(words_from_text(text))


def spoken(site_name: Bilingual, facts: Facts) -> Bilingual:
    """ "On <site>: <typed facts>". The site's name comes from the signed registry, never
    from the page; the rest is the document reader's grounded template."""
    body = explain(facts)
    out = Bilingual(ta=f"{site_name.ta}: {body.ta}", en=f"On {site_name.en}: {body.en}")
    check_grounded(out.ta, facts)
    check_grounded(out.en, facts)
    return out
