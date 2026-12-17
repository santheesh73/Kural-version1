"""K-08: the PWA's nginx tells the API who the client is, and only nginx is believed."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_nginx_overwrites_x_forwarded_for_with_the_address_it_accepted() -> None:
    conf = (ROOT / "infra/docker/nginx.conf").read_text()
    assert re.search(r"proxy_set_header\s+X-Forwarded-For\s+\$remote_addr\s*;", conf)
    # `$proxy_add_x_forwarded_for` would keep what the client sent: spoofable.
    assert "proxy_add_x_forwarded_for" not in conf


def _addr(value: str) -> str:
    # `${FRONTEND_PREFIX:-172.31.250}.10` -> its default value.
    return re.sub(r"\$\{[A-Z_]+:-([^}]*)\}", r"\1", value)


def test_the_api_trusts_exactly_the_two_web_containers_and_nothing_wider() -> None:
    env = COMPOSE["services"]["api"]["environment"]["TRUSTED_PROXIES"]
    trusted = [ipaddress.ip_network(_addr(x)) for x in env.split(",")]
    assert all(n.prefixlen == 32 for n in trusted), "a wider network would trust other hosts"
    web = {
        ipaddress.ip_address(_addr(COMPOSE["services"][n]["networks"]["frontend"]["ipv4_address"]))
        for n in ("pwa", "admin")
    }
    assert {n.network_address for n in trusted} == web


def test_the_web_containers_sit_in_the_pinned_frontend_subnet() -> None:
    subnet = ipaddress.ip_network(
        _addr(COMPOSE["networks"]["frontend"]["ipam"]["config"][0]["subnet"])
    )
    for n in ("pwa", "admin"):
        ip = ipaddress.ip_address(
            _addr(COMPOSE["services"][n]["networks"]["frontend"]["ipv4_address"])
        )
        assert ip in subnet and ip != subnet.network_address
    # The Docker gateway (.1) is where a direct hit on the published port comes from.
    gateway = subnet.network_address + 1
    assert all(
        gateway != ipaddress.ip_network(_addr(x)).network_address
        for x in COMPOSE["services"]["api"]["environment"]["TRUSTED_PROXIES"].split(",")
    )
