"""Access JWTs (HS256, 15 min). Passkeys are the login path; this only carries the session.

Rotation: every token carries ``kid`` (a fingerprint of its secret, never the secret).
New tokens use the current secret; tokens from a previous secret verify until they
expire, so rotating JWT_SECRET does not log everyone out mid-task.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import jwt

ISSUER = "kural-api"
AUDIENCE = "kural"


def kid_of(secret: str) -> str:
    return hashlib.sha256(b"kural-jwt-kid:" + secret.encode()).hexdigest()[:16]


def issue(
    secret: str,
    user_id: str,
    ttl_s: int,
    *,
    admin: bool = False,
    sid: str | None = None,
    auth_at: datetime | None = None,
) -> str:
    """``sid`` = refresh-token family (revocable); ``aat`` = last passkey/OTP check."""
    # A process without the real secret (the executor) must fail here, not sign with "".
    if len(secret) < 32:
        raise ValueError("refusing to sign a session with a missing or short JWT secret")
    now = datetime.now(UTC)
    extra: dict[str, object] = {}
    if sid is not None:
        extra["sid"] = sid
    if auth_at is not None:
        extra["aat"] = int(auth_at.timestamp())
    return jwt.encode(
        {
            **extra,
            "sub": user_id,
            "adm": admin,
            "iat": now,
            "exp": now + timedelta(seconds=ttl_s),
            "aud": AUDIENCE,
            "iss": ISSUER,
            "typ": "access",
        },
        secret,
        algorithm="HS256",
        headers={"kid": kid_of(secret)},
    )


def decode(secret: str, token: str, previous: Sequence[str] = ()) -> dict[str, object]:
    """Verify with the secret named by ``kid``. Unknown kid -> rejected (no trial loop)."""
    by_kid = {kid_of(s): s for s in (secret, *previous)}
    kid = jwt.get_unverified_header(token).get("kid")
    key = by_kid.get(kid) if isinstance(kid, str) else None
    if key is None:
        raise jwt.InvalidTokenError("unknown key id")
    out: dict[str, object] = jwt.decode(
        token,
        key,
        algorithms=["HS256"],  # pinned: never accept "none" or an attacker-chosen alg
        audience=AUDIENCE,
        issuer=ISSUER,
        options={"require": ["exp", "iat", "sub", "aud", "iss"]},
    )
    if out.get("typ") != "access":
        raise jwt.InvalidTokenError("wrong token type")
    return out
