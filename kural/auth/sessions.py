"""Sessions: 15-min access JWT + rotating, device-bound refresh token.

Why this shape:
* The refresh token lives only in an httpOnly, SameSite=Strict cookie scoped to /auth,
  so page script (and any XSS) can't read it. Only its SHA-256 is stored.
* Every refresh rotates it. Each token is one ``sessions`` row; rows from one login share
  ``family_id``. Presenting an already-rotated token means it was copied: the whole
  family is revoked (reuse detection) and the user signs in again.
* A refresh must also present the device key header whose hash was recorded at login,
  and the CSRF token (double-submit cookie + header, also bound to the row).
* Access tokens carry ``sid`` = family; revoking a family puts the sid on a Redis deny
  list for the access-token lifetime, so revocation takes effect at once.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import Device, Session

REFRESH_COOKIE = "kural_rt"
CSRF_COOKIE = "kural_csrf"
CSRF_HEADER = "x-csrf-token"
DEVICE_HEADER = "x-kural-device"


class RefreshError(Exception):
    """Refresh refused. ``reuse`` means a rotated token came back (likely theft)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def k_revoked(sid: str) -> str:
    return f"kural:auth:revoked:{sid}"


@dataclass(frozen=True)
class Issued:
    refresh_token: str
    csrf_token: str
    family_id: uuid.UUID
    user_id: uuid.UUID
    auth_at: datetime


def valid_device_key(key: str | None) -> bool:
    # Client-generated random key (>=128 bits, base64url). Never stored in clear.
    return key is not None and 22 <= len(key) <= 128 and key.isascii()


async def device_for(
    s: AsyncSession, user_id: uuid.UUID, device_key: str, label: str, now: datetime
) -> Device:
    kh = sha(device_key)
    dev = (
        await s.execute(
            select(Device).where(
                Device.user_id == user_id, Device.key_hash == kh, Device.revoked_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    if dev is None:
        dev = Device(user_id=user_id, label=label[:100] or "device", key_hash=kh)
        s.add(dev)
        await s.flush()
    dev.last_seen_at = now
    return dev


async def start(
    s: AsyncSession,
    user_id: uuid.UUID,
    device: Device,
    now: datetime,
    ttl: timedelta,
    *,
    family_id: uuid.UUID | None = None,
    auth_at: datetime | None = None,
) -> Issued:
    refresh, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    fam = family_id or uuid.uuid4()
    at = auth_at or now
    s.add(
        Session(
            user_id=user_id,
            device_id=device.id,
            family_id=fam,
            refresh_hash=sha(refresh),
            csrf_hash=sha(csrf),
            auth_at=at,
            expires_at=now + ttl,
        )
    )
    await s.flush()
    return Issued(refresh, csrf, fam, user_id, at)


async def revoke_family(
    s: AsyncSession, redis: Redis, family_id: uuid.UUID, now: datetime, access_ttl_s: int
) -> None:
    await s.execute(
        update(Session)
        .where(Session.family_id == family_id, Session.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await redis.set(k_revoked(str(family_id)), "1", ex=access_ttl_s + 60)


async def revoke_where(
    s: AsyncSession, redis: Redis, now: datetime, access_ttl_s: int, *conds: object
) -> int:
    fams = {
        f
        for (f,) in (
            await s.execute(
                select(Session.family_id).where(Session.revoked_at.is_(None), *conds)  # type: ignore[arg-type]
            )
        ).all()
        if f is not None
    }
    for fam in fams:
        await revoke_family(s, redis, fam, now, access_ttl_s)
    return len(fams)


async def rotate(
    s: AsyncSession,
    redis: Redis,
    *,
    refresh_token: str | None,
    csrf_cookie: str | None,
    csrf_header: str | None,
    device_key: str | None,
    now: datetime,
    ttl: timedelta,
    access_ttl_s: int,
) -> Issued:
    if not refresh_token:
        raise RefreshError("no_session")
    # Double-submit CSRF: a cross-site form can send the cookie but can't read it to
    # copy it into the header.
    if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
        raise RefreshError("csrf")
    row = (
        await s.execute(
            select(Session).where(Session.refresh_hash == sha(refresh_token)).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.family_id is None:
        raise RefreshError("no_session")
    if row.rotated_at is not None:
        # Reuse of a rotated token: someone else has (had) a copy. Kill the family.
        await revoke_family(s, redis, row.family_id, now, access_ttl_s)
        await s.commit()
        raise RefreshError("reuse")
    if row.revoked_at is not None or row.expires_at <= now:
        raise RefreshError("expired")
    if row.csrf_hash is None or not hmac.compare_digest(row.csrf_hash, sha(csrf_header)):
        raise RefreshError("csrf")
    dev = await s.get(Device, row.device_id) if row.device_id else None
    if (
        dev is None
        or dev.revoked_at is not None
        or not valid_device_key(device_key)
        or dev.key_hash is None
        or not hmac.compare_digest(dev.key_hash, sha(device_key or ""))
    ):
        # Token presented from another device: treat like theft.
        await revoke_family(s, redis, row.family_id, now, access_ttl_s)
        await s.commit()
        raise RefreshError("device")
    row.rotated_at = now
    dev.last_seen_at = now
    return await start(s, row.user_id, dev, now, ttl, family_id=row.family_id, auth_at=row.auth_at)


async def mark_reauth(s: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await s.execute(
        update(Session)
        .where(Session.family_id == family_id, Session.revoked_at.is_(None))
        .values(auth_at=now)
    )


async def is_revoked(redis: Redis, sid: str) -> bool:
    return bool(await redis.exists(k_revoked(sid)))
