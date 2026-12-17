"""AUDIT Phase 2 - scam shield (kural/guard/scam_shield.py). Pure, no network."""
from __future__ import annotations

import pytest

from kural.guard.scam_shield import check_url

OFFICIAL = ["https://www.tnebltd.gov.in/x", "https://tnebltd.gov.in", "https://WWW.TNEBLTD.GOV.IN/", "http://tnebltd.gov.in:443/a?b=c"]
LOOKALIKES = [
    "https://tnebltd.gov.in.evil.com/", "https://tnebltd-gov.in/", "https://tnebItd.gov.in/",  # capital I for l
    "https://tnebltd.gov.in@evil.com/", "https://evil.com/tnebltd.gov.in", "https://tnebl-td.gov.in",
    "https://tneb1td.gov.in", "https://tnebltd.gov.in-bill-pay.com", "https://xn--tnebltd-9ve.gov.in",
    "https://tnebltd.gov.co.in", "https://tnebitd.gov.in", "https://tnebltd.gov.in\\@evil.com",
    "https://tnebltd.gov.in%2eevil.com", "https://tnebltd.gov.in%00.evil.com",
]


@pytest.mark.parametrize("u", OFFICIAL)
def test_official_hosts_pass(u):
    assert check_url(u, official=("tnebltd.gov.in",)).verdict == "official"


@pytest.mark.parametrize("u", LOOKALIKES)
def test_lookalikes_never_official(u):
    assert check_url(u, official=("tnebltd.gov.in",)).verdict != "official", u


def test_A17_builtin_official_list_matches_the_live_skill_domains():
    """FINDING A-17 (Low/Medium, UNVERIFIED externally): OFFICIAL_DOMAINS (used by the public /scam check and any caller that
    omits `official`) lists tnpdcl.gov.in but NOT tnpdcl.org / tnebnet.org, which docs and skills/live/ treat as official. The real
    organisation site would be reported as a LOOKALIKE of the listed one. Cannot confirm which domain is correct offline."""
    for u in ("https://www.tnpdcl.org/", "https://www.tnebnet.org/", "https://www.tnebltd.gov.in/"):
        assert check_url(u).verdict == "official", (u, check_url(u))
