"""One list of official domains (audit K-15): the scam shield and every skill agree, and a
domain is only called official when the registry says how far it was checked."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from kural.guard.scam_shield import (
    CONFIRMED_STATUSES,
    OFFICIAL_DOMAINS,
    PROTECTED_ONLY,
    REGISTRY_PATH,
    check_url,
    load_registry,
    registrable_domain,
)

ROOT = Path(__file__).resolve().parents[2]
SKILL_FILES = sorted(
    [*(ROOT / "skills/practice").glob("*.yaml"), *(ROOT / "skills/live").glob("*.yaml")]
)
UNCONFIRMED = {e["domain"] for e in load_registry() if e["status"] == "unconfirmed"}


def test_the_registry_loads_and_every_confirmed_entry_has_a_status_we_know() -> None:
    entries = load_registry()
    assert entries and {e["status"] for e in entries} <= CONFIRMED_STATUSES | {"unconfirmed"}
    assert set(OFFICIAL_DOMAINS) | set(PROTECTED_ONLY) == {e["domain"] for e in entries}


def test_verified_and_linked_domains_carry_their_evidence_and_date() -> None:
    for e in load_registry():
        if e["status"] in ("verified", "linked"):
            assert e["evidence"].strip() and e["checked_on"].strip(), e["domain"]


@pytest.mark.parametrize("bad", ["status: maybe", "status: verified"])
def test_a_typo_in_a_status_or_missing_evidence_is_refused(bad: str, tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text(f"version: 1\ndomains:\n  - domain: example.org\n    {bad}\n")
    with pytest.raises(ValueError):
        load_registry(f)


def test_a_duplicate_domain_is_refused(tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text(
        "version: 1\ndomains:\n"
        "  - {domain: a.org, status: listed}\n"
        "  - {domain: a.org, status: listed}\n"
    )
    with pytest.raises(ValueError, match="duplicated"):
        load_registry(f)


@pytest.mark.parametrize("path", SKILL_FILES, ids=lambda p: p.name)
def test_every_skill_domain_is_in_the_registry_as_confirmed(path: Path) -> None:
    skill = yaml.safe_load(path.read_text())
    hosts = [*skill["official_domains"], *skill["domain_allowlist"]]
    for h in hosts:
        reg = registrable_domain(urlsplit(f"//{h}").hostname or h)
        assert reg in OFFICIAL_DOMAINS, (
            f"{path.name}: {h} ({reg}) is not an official domain in {REGISTRY_PATH.name}; "
            "add it there with its evidence, or the scam shield would call it unknown"
        )
        assert check_url(f"https://{h}/").verdict == "official", h


def test_the_explore_registry_sites_are_in_the_official_list_too() -> None:
    sites = yaml.safe_load((ROOT / "kural/explore/official_domains.yaml").read_text())["sites"]
    for site in sites:
        host = urlsplit(site["origin"]).hostname or ""
        assert registrable_domain(host) in OFFICIAL_DOMAINS, site["origin"]


def test_the_domains_the_live_skill_relies_on_are_official_not_lookalikes() -> None:
    for u in (
        "https://www.tnpdcl.org/",
        "https://www.tnebltd.gov.in/BillStatus/billstatus.xhtml",
        "https://www.tnebnet.org/awp/login",
    ):
        assert check_url(u).verdict == "official", u


def test_a_domain_nobody_has_confirmed_is_never_called_official() -> None:
    assert UNCONFIRMED  # the registry says so honestly
    for d in UNCONFIRMED:
        assert check_url(f"https://{d}/").verdict != "official", d
    # ...but a lookalike of it is still flagged
    assert check_url("https://tangedco-bill-pay.com/login").verdict == "lookalike"
