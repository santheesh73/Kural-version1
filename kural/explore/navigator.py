"""Which link to follow next: a deterministic keyword match, never a model.

Page text is untrusted. Here it is only *compared* with the request's topic words, and
the only output is an index into the list of same-site links, so a planted instruction
can at most make Kural read a different page of the same official site.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "for",
        "to",
        "in",
        "on",
        "at",
        "and",
        "or",
        "is",
        "are",
        "my",
        "me",
        "i",
        "please",
        "tell",
        "what",
        "when",
        "where",
        "about",
        "can",
        "you",
        "show",
        "find",
        "check",
        "read",
        "இந்த",
        "என்",
        "எனக்கு",
        "என்ன",
        "எப்போது",
        "பற்றி",
        "சொல்லு",
    ]
)
# Links that could change something even as a plain GET ("/logout", "?delete=1") or that
# lead to a form are never followed, whatever their text says. The link text is checked
# for verbs only, so a notice titled "Bill payment last date extended" can still be read;
# the URL (path and query) is checked for the nouns too.
_VERBS = (
    r"apply|submit|pay|register|sign\s*(?:in|up|out)|log\s*(?:in|out)|login|logout|buy"
    r"|donate|delete|remove|cancel|unsubscribe|subscribe|confirm|book|order|upload|edit"
    r"|update|change|reset|otp|password|cart|checkout"
)
# Tamil verbs take suffixes ("விண்ணப்பிக்கவும்"), so they match as prefixes.
_TA_VERBS = r"விண்ணப்பி|செலுத்து|பதிவு\s*செய்|நீக்கு|ரத்து"
_ACTION = re.compile(rf"(?i)\b(?:{_VERBS})\b|{_TA_VERBS}")
_URL_NOUNS = r"payment|registration|signin|signup|session|auth"
_ACTION_URL = re.compile(rf"(?i)(?:{_VERBS}|{_TA_VERBS}|{_URL_NOUNS})")
MAX_LINKS = 200
MAX_NAME = 120


@dataclass(frozen=True)
class Link:
    name: str
    url: str


def words_of(text: str) -> list[str]:
    """Letters, combining marks and digits in runs: Tamil vowel signs are marks (Mc/Mn),
    so a plain ``\\w`` would cut Tamil words apart."""
    norm = unicodedata.normalize("NFC", text).casefold()
    out: list[str] = []
    cur: list[str] = []
    for ch in norm:
        if unicodedata.category(ch)[0] in "LMN":
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return [w for w in out if w not in _STOP]


def origin_of(url: str) -> str:
    p = urlsplit(url)
    port = f":{p.port}" if p.port else ""
    return f"{p.scheme}://{(p.hostname or '').lower()}{port}"


def same_site(url: str, origin: str) -> bool:
    return origin_of(url) == origin


def resolve(base: str, href: str) -> str | None:
    """Absolute http(s) URL without its fragment, or None for anything else
    (``javascript:``, ``mailto:``, ``data:``…). Same-site is checked separately."""
    try:
        url = urljoin(base, href.strip())
        parts = urlsplit(url)
        _ = parts.port  # raises on a malformed port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    return parts._replace(fragment="").geturl()


def is_action(link: Link) -> bool:
    parts = urlsplit(link.url)
    return bool(_ACTION.search(link.name) or _ACTION_URL.search(parts.path + "?" + parts.query))


def pick(links: list[Link], topic: set[str], origin: str, visited: set[str]) -> int | None:
    """Index of the same-site, not-yet-visited, non-action link whose name shares the
    most words with the topic; ties go to the first. None when nothing matches."""
    best: tuple[int, int] | None = None
    for i, link in enumerate(links[:MAX_LINKS]):
        if not same_site(link.url, origin) or link.url in visited or is_action(link):
            continue
        score = len(set(words_of(link.name[:MAX_NAME])) & topic)
        if score and (best is None or score > best[0]):
            best = (score, i)
    return best[1] if best else None
