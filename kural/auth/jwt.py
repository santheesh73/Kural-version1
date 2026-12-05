"""Session JWTs (HS256, short-lived). Passkeys (WebAuthn) are the TODO login path."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt


def issue(secret: str, user_id: str, ttl_s: int, *, admin: bool = False) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": user_id,
            "adm": admin,
            "iat": now,
            "exp": now + timedelta(seconds=ttl_s),
            "aud": "kural",
        },
        secret,
        algorithm="HS256",
    )


def decode(secret: str, token: str) -> dict[str, object]:
    out: dict[str, object] = jwt.decode(token, secret, algorithms=["HS256"], audience="kural")
    return out
