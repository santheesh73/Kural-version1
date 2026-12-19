"""Which containers can reach which (audit K-23), read from docker-compose.yml.

A compose network is two-way, so the only way to keep a compromised worker away from the
API's port 8000 is to give them no network in common. The checks below are about the
network *graph*; whether Docker really enforces it needs Docker (scripts/compose_smoke.sh).
"""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES: dict[str, Any] = COMPOSE["services"]
NETWORKS: dict[str, Any] = COMPOSE["networks"]

WORKER_SIDE = ["worker", "forge-sandbox", "maintenance", "beat"]
API_SIDE = ["api", "migrate", "voice-local", "ollama"]
BOTH_SIDES = {"postgres", "redis"}  # the only services both halves are meant to share


def nets(name: str) -> set[str]:
    return set(SERVICES[name].get("networks", []))  # a list, or a dict of name -> options


def test_no_worker_shares_a_network_with_the_api() -> None:
    for w in WORKER_SIDE:
        assert nets(w) & nets("api") == set(), f"{w} can reach the API"
        for a in API_SIDE:
            assert nets(w) & nets(a) == set(), f"{w} shares a network with {a}"


def test_only_the_databases_sit_on_both_halves() -> None:
    both = {
        name
        for name in SERVICES
        if nets(name) & {"backend"} and nets(name) & {"api-data"}  # on both data networks
    }
    assert both == BOTH_SIDES


def test_the_parser_shares_one_network_with_the_api_and_nothing_else() -> None:
    assert nets("doc-parser") == {"parser"}
    assert {n for n in SERVICES if "parser" in nets(n)} == {"api", "doc-parser"}


def test_every_inner_network_is_internal() -> None:
    for name, cfg in NETWORKS.items():
        if name in ("frontend", "internet"):
            continue
        assert (cfg or {}).get("internal") is True, f"{name} is not internal"


def test_the_api_refuses_connections_from_the_parser_network() -> None:
    """The one network the API must share with something it should not hear from."""
    subnet = NETWORKS["parser"]["ipam"]["config"][0]["subnet"]
    deny = SERVICES["api"]["environment"]["DENY_PEER_CIDRS"]
    assert subnet == deny  # same text, so the same ${PARSER_PREFIX} default in both places
    assert ipaddress.ip_network(subnet.replace("${PARSER_PREFIX:-", "").replace("}", ""))
