"""Per-client-IP rate limits (abuse/brute-force protection in front of everything).

- Buckets per route family; auth endpoints are tightest (OTP/passkey brute force).
- The IP is HMAC-ed with the server pepper before it becomes a Redis key: raw IPs
  (personal data) are never stored.
- X-Forwarded-For is only honoured when the direct peer is a configured trusted proxy;
  otherwise any client could spoof its address and dodge the limit.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass

from kural.guard.policy import RateLimiter

WINDOW_S = 60


@dataclass(frozen=True)
class Bucket:
    name: str
    limit: int  # requests per WINDOW_S


AUTH = Bucket("auth", 20)
SENSITIVE = Bucket("sensitive", 60)  # confirm, secret entry, guardian decisions
DEFAULT = Bucket("default", 600)
# K-16: probes were exempt, which made /readyz a free amplifier. They get their own roomy
# bucket instead (an orchestrator probes a few times a second at most).
HEALTH = Bucket("health", 120)
HEALTH_PATHS = ("/healthz", "/readyz")


def bucket_for(path: str) -> Bucket | None:
    if path in HEALTH_PATHS:
        return HEALTH
    if path.startswith("/auth"):
        return AUTH
    if path.endswith(("/confirm", "/secret")) or path.startswith("/guardian"):
        return SENSITIVE
    return DEFAULT


def client_ip(peer: str | None, forwarded_for: str | None, trusted: Sequence[str]) -> str:
    """Rightmost address not belonging to a trusted proxy."""
    nets = [ipaddress.ip_network(c, strict=False) for c in trusted]

    def is_trusted(addr: str) -> bool:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return False
        return any(ip in n for n in nets)

    peer = peer or "unknown"
    if not forwarded_for or not is_trusted(peer):
        return peer
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops):
        if not is_trusted(hop):
            return hop
    return peer


def ip_key(pepper: bytes, ip: str, bucket: Bucket) -> str:
    digest = hmac.new(pepper, ip.encode(), hashlib.sha256).hexdigest()[:32]
    return f"ip:{bucket.name}:{digest}"


async def allow(limiter: RateLimiter, pepper: bytes, ip: str, path: str) -> Bucket | None:
    """None if allowed; the exceeded bucket otherwise."""
    b = bucket_for(path)
    if b is None:
        return None
    ok = await limiter.hit(ip_key(pepper, ip, b), limit=b.limit, window_s=WINDOW_S)
    return None if ok else b
