from __future__ import annotations

import pytest

from kural.guard.ip_limit import (
    AUTH,
    DEFAULT,
    HEALTH,
    SENSITIVE,
    allow,
    bucket_for,
    client_ip,
    ip_key,
)
from kural.guard.policy import MemoryRateLimiter

PEPPER = b"p" * 32


@pytest.mark.parametrize(
    ("path", "bucket"),
    [
        ("/auth/dev-login", AUTH),
        ("/runs/abc/steps/submit/confirm", SENSITIVE),
        ("/runs/abc/steps/pin/secret", SENSITIVE),
        ("/guardian/approve", SENSITIVE),
        ("/runs", DEFAULT),
        ("/healthz", HEALTH),  # K-16: probes are limited, not exempt
    ],
)
def test_buckets(path: str, bucket: object) -> None:
    assert bucket_for(path) == bucket


def test_xff_ignored_from_untrusted_peer() -> None:
    # A client cannot pick its own identity by sending X-Forwarded-For.
    assert client_ip("203.0.113.9", "1.2.3.4", trusted=[]) == "203.0.113.9"
    assert client_ip("203.0.113.9", "1.2.3.4", trusted=["10.0.0.0/8"]) == "203.0.113.9"


def test_xff_from_trusted_proxy_uses_rightmost_untrusted_hop() -> None:
    # The client controls the left part of the header; only the hop our proxy saw counts.
    ip = client_ip("10.0.0.2", "6.6.6.6, 198.51.100.7, 10.0.0.5", trusted=["10.0.0.0/8"])
    assert ip == "198.51.100.7"


def test_raw_ip_never_in_key() -> None:
    k = ip_key(PEPPER, "198.51.100.7", AUTH)
    assert "198.51.100.7" not in k and k.startswith("ip:auth:")
    assert k != ip_key(b"q" * 32, "198.51.100.7", AUTH)


async def test_auth_bucket_trips_and_is_per_ip() -> None:
    lim = MemoryRateLimiter()
    for _ in range(AUTH.limit):
        assert await allow(lim, PEPPER, "198.51.100.7", "/auth/dev-login") is None
    assert await allow(lim, PEPPER, "198.51.100.7", "/auth/dev-login") == AUTH
    # Another client is unaffected; other buckets for the same IP are separate.
    assert await allow(lim, PEPPER, "198.51.100.8", "/auth/dev-login") is None
    assert await allow(lim, PEPPER, "198.51.100.7", "/runs") is None


async def test_probes_are_limited_in_their_own_bucket() -> None:
    # K-16: /healthz and /readyz used to be exempt (free to hammer). They now count, in a
    # bucket roomy enough for any orchestrator and separate from the user-facing ones.
    lim = MemoryRateLimiter()
    for _ in range(HEALTH.limit):
        assert await allow(lim, PEPPER, "x", "/healthz") is None
    assert await allow(lim, PEPPER, "x", "/healthz") == HEALTH
    assert await allow(lim, PEPPER, "x", "/runs") is None  # the others are untouched


# --- K-08: the real client address behind nginx --------------------------------------

NGINX = "172.31.250.10"
TRUSTED = [f"{NGINX}/32", "172.31.250.11/32"]


def test_a_header_sent_straight_to_the_api_is_ignored() -> None:
    # The published port is reached from the Docker gateway, which is not a trusted proxy.
    assert client_ip("172.31.250.1", "9.9.9.9", trusted=TRUSTED) == "172.31.250.1"


def test_nginx_overwrites_the_header_so_a_forged_one_cannot_win() -> None:
    # nginx sets X-Forwarded-For to the address it accepted (see the nginx test below), so
    # the API sees exactly one hop whatever the client sent.
    assert client_ip(NGINX, "198.51.100.7", trusted=TRUSTED) == "198.51.100.7"


def test_a_client_that_forges_hops_still_gets_the_address_nginx_saw() -> None:
    # Were a proxy to append instead, the rightmost untrusted hop is still the real one.
    assert client_ip(NGINX, "1.1.1.1, 198.51.100.7", trusted=TRUSTED) == "198.51.100.7"


def test_a_malformed_header_value_is_not_an_address_and_is_never_trusted() -> None:
    assert client_ip(NGINX, "not-an-ip", trusted=TRUSTED) == "not-an-ip"
    assert client_ip(NGINX, "", trusted=TRUSTED) == NGINX


def test_different_users_behind_nginx_get_different_buckets() -> None:
    a = client_ip(NGINX, "198.51.100.7", trusted=TRUSTED)
    b = client_ip(NGINX, "203.0.113.20", trusted=TRUSTED)
    assert ip_key(PEPPER, a, AUTH) != ip_key(PEPPER, b, AUTH)
