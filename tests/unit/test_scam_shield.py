from __future__ import annotations

from kural.guard.scam_shield import check_url, registrable_domain


def test_official() -> None:
    v = check_url("https://www.tnebltd.gov.in/billstatus")
    assert v.verdict == "official" and v.matched_official == "tnebltd.gov.in"


def test_homoglyph_cyrillic() -> None:
    v = check_url("https://tnebltd.gоv.in/")  # Cyrillic 'о'
    assert v.verdict == "lookalike"
    assert any("homoglyph" in r or "non-ascii" in r for r in v.reasons)
    assert v.warning is not None and "NOT the official" in v.warning.en


def test_punycode_homoglyph() -> None:
    host = "tаngedco.gov.in".encode("idna").decode()  # Cyrillic 'а'
    assert check_url(f"https://{host}/").verdict == "lookalike"


def test_typosquat() -> None:
    v = check_url("https://tnebtld.gov.in/")
    assert v.verdict == "lookalike" and v.matched_official == "tnebltd.gov.in"


def test_suspicious_suffix_on_other_domain() -> None:
    v = check_url("https://tangedco-bill-pay.com/login")
    assert v.verdict == "lookalike"
    assert any("suspicious" in r for r in v.reasons)


def test_unrelated_unknown() -> None:
    assert check_url("https://wikipedia.org").verdict == "unknown"


def test_registrable_domain() -> None:
    assert registrable_domain("a.b.tnebltd.gov.in") == "tnebltd.gov.in"
    assert registrable_domain("x.example.com") == "example.com"
