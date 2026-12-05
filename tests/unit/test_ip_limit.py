from __future__ import annotations

import pytest

from kural.guard.ip_limit import AUTH, DEFAULT, SENSITIVE, allow, bucket_for, client_ip, ip_key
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
        ("/healthz", None),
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


async def test_exempt_paths_never_count() -> None:
    lim = MemoryRateLimiter()
    for _ in range(1000):
        assert await allow(lim, PEPPER, "x", "/healthz") is None
    assert lim.counts == {}
