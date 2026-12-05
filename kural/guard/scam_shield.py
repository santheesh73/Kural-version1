"""Lookalike-domain detector (homoglyphs, typosquats, suspicious tokens)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

import tldextract

from kural.contracts.common import Bilingual

OFFICIAL_DOMAINS: tuple[str, ...] = (
    "tnebltd.gov.in",
    "tangedco.gov.in",
    "tnpdcl.gov.in",
    "tnreginet.gov.in",
    "uidai.gov.in",
    "incometax.gov.in",
    "onlinesbi.sbi",
    "practice.kural.local",
)

SUSPICIOUS_TOKENS = (
    "bill-pay",
    "billpay",
    "kyc",
    "update",
    "verify",
    "refund",
    "secure-login",
    "login-",
    "-pay",
    "reward",
    "helpdesk",
)

# Minimal confusables map (subset of Unicode TR39 that matters for Latin domains).
_CONFUSABLES = {
    "а": "a",
    "е": "e",
    "о": "o",
    "р": "p",
    "с": "c",
    "х": "x",
    "у": "y",
    "і": "i",
    "ј": "j",
    "ѕ": "s",
    "ԁ": "d",
    "ɡ": "g",
    "ο": "o",
    "α": "a",
    "ν": "v",
    "τ": "t",
    "ι": "i",
    "κ": "k",
    "ϲ": "c",
    "0": "o",
    "1": "l",
    "3": "e",
    "5": "s",
    "ı": "i",
}


def skeleton(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).casefold()
    s = "".join(_CONFUSABLES.get(c, c) for c in s)
    s = s.replace("rn", "m").replace("vv", "w").replace("cl", "d").replace("i", "l")
    return s


def _decode_host(host: str) -> str:
    try:
        return host.encode("ascii").decode("idna") if "xn--" in host else host
    except UnicodeError:
        return host


# Public Suffix List from tldextract's bundled snapshot. suffix_list_urls=() means it
# never fetches over the network (deterministic, works in the sandbox, no SSRF surface).
# Private suffixes are included: on "evil.github.io" the attacker owns "evil.github.io",
# so it must not collapse to "github.io".
_PSL = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)


def registrable_domain(host: str) -> str:
    """eTLD+1 per the Public Suffix List; the bare host for non-public names (.local)."""
    host = host.lower().strip(".")
    reg = _PSL(host).top_domain_under_public_suffix
    return reg or host


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


@dataclass
class Verdict:
    verdict: Literal["official", "lookalike", "unknown"]
    matched_official: str | None = None
    reasons: list[str] = field(default_factory=list)
    warning: Bilingual | None = None


def _warn(official: str) -> Bilingual:
    return Bilingual(
        ta=f"எச்சரிக்கை: இந்த இணையதளம் {official} போல் தெரிகிறது, ஆனால் அது அதிகாரப்பூர்வமானது அல்ல. "
        "எந்த தகவலையும் கொடுக்காதீர்கள்.",
        en=f"Warning: this website looks like {official} but is NOT the official site. "
        "Do not enter any details.",
    )


def check_url(url: str, official: tuple[str, ...] = OFFICIAL_DOMAINS) -> Verdict:
    host = _decode_host((urlparse(url).hostname or url).lower())
    reg = registrable_domain(host)
    if reg in official or host in official:
        return Verdict("official", matched_official=reg if reg in official else host)
    reasons: list[str] = []
    best: str | None = None
    sk = skeleton(reg)
    if any(ord(c) > 127 for c in host):
        reasons.append("non-ascii characters in domain")
    for off in official:
        off_sk = skeleton(off)
        off_label = off.split(".")[0]
        if sk == off_sk:
            reasons.append("homoglyph of official domain")
            best = off
        elif _edit_distance(sk, off_sk) <= 2:
            reasons.append("typosquat (small edit distance)")
            best = off
        elif off_label in skeleton(host) and len(off_label) >= 5:
            reasons.append("contains official name on another domain")
            best = off
        if best:
            break
    toks = [t for t in SUSPICIOUS_TOKENS if t in host]
    if toks:
        reasons.append("suspicious tokens: " + ",".join(toks))
    if best:
        return Verdict("lookalike", matched_official=best, reasons=reasons, warning=_warn(best))
    return Verdict("unknown", reasons=reasons)
