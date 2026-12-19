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


# --- K-11: the static apps send their security headers from nginx --------------------------


def _header(conf: str, name: str) -> str:
    m = re.search(rf'add_header\s+{name}\s+(?:"([^"]+)"|(\S+))\s+always\s*;', conf)
    assert m, f"nginx.conf does not send {name} (with `always`)"
    return m.group(1) or m.group(2)


def _directives(policy: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            out[words[0]] = set(words[1:])
    return out


def _meta_policies() -> dict[str, dict[str, set[str]]]:
    out = {}
    for app in ("pwa", "admin"):
        html = (ROOT / "apps" / app / "index.html").read_text()
        m = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', html)
        assert m, f"{app} has no CSP meta tag"
        out[app] = _directives(m.group(1))
    return out


def test_nginx_sends_a_content_security_policy_that_forbids_framing_and_inline_scripts() -> None:
    csp = _directives(
        _header((ROOT / "infra/docker/nginx.conf").read_text(), "Content-Security-Policy")
    )
    assert csp["frame-ancestors"] == {"'none'"}  # what a <meta> tag cannot do
    assert csp["default-src"] == {"'self'"}
    assert csp["script-src"] == {"'self'"}  # no unsafe-inline, no unsafe-eval, no hosts
    assert csp["object-src"] == {"'none'"} and csp["base-uri"] == {"'none'"}
    for name, sources in csp.items():
        assert "'unsafe-eval'" not in sources and "*" not in sources, name
        if name != "style-src":
            assert "'unsafe-inline'" not in sources, name


def test_the_header_allows_everything_the_pwa_needs_so_the_header_never_breaks_it() -> None:
    # Header and meta tag are both enforced, so the header must not be narrower than the PWA's
    # own policy or it would block something the app legitimately loads.
    csp = _directives(
        _header((ROOT / "infra/docker/nginx.conf").read_text(), "Content-Security-Policy")
    )
    for name, sources in _meta_policies()["pwa"].items():
        if name == "frame-ancestors":
            continue
        assert sources <= csp.get(name, csp["default-src"]), name


def test_nginx_sends_hsts_and_the_other_headers() -> None:
    conf = (ROOT / "infra/docker/nginx.conf").read_text()
    hsts = _header(conf, "Strict-Transport-Security")
    assert "max-age=" in hsts and int(re.search(r"max-age=(\d+)", hsts).group(1)) >= 31536000  # type: ignore[union-attr]
    assert _header(conf, "X-Content-Type-Options") == "nosniff"
    assert _header(conf, "X-Frame-Options") == "DENY"


def test_the_static_location_has_no_add_header_that_would_drop_the_server_level_ones() -> None:
    conf = (ROOT / "infra/docker/nginx.conf").read_text()
    block = re.search(r"location\s+/\s*\{(.*?)\}", conf, re.S)
    assert block, "no `location /` block"
    assert "add_header" not in block.group(1)
