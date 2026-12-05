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


# ---- Public Suffix List (phase 2) ------------------------------------------------------
import pytest  # noqa: E402


@pytest.mark.parametrize(
    ("host", "reg"),
    [
        ("www.tnebltd.gov.in", "tnebltd.gov.in"),
        ("pay.onlinesbi.sbi", "onlinesbi.sbi"),
        ("x.co.uk", "x.co.uk"),
        # Private PSL suffix: the attacker owns evil.github.io, not github.io.
        ("evil.github.io", "evil.github.io"),
        ("practice.kural.local", "practice.kural.local"),
    ],
)
def test_registrable_domain_uses_psl(host: str, reg: str) -> None:
    assert registrable_domain(host) == reg


def test_official_subdomain_is_official() -> None:
    assert check_url("https://www.tnebltd.gov.in/pay").verdict == "official"


def test_official_name_on_other_suffix_is_lookalike() -> None:
    v = check_url("https://tnebltd.gov.in.bill-pay.co/login")
    assert v.verdict == "lookalike" and v.warning is not None


def test_psl_lookup_never_touches_network(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def boom(*a: object, **k: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    import tldextract

    ex = tldextract.TLDExtract(
        suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True
    )
    assert ex("a.b.example.co.in").top_domain_under_public_suffix == "example.co.in"
