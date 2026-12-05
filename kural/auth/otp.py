"""OTP fallback login (for users without a passkey on this device).

The delivery channel (SMS provider vs WhatsApp) is still undecided, so delivery is an
interface with a fake. Limits, all per phone-number hash (the number itself is never
stored):
* at most ``max_requests`` codes per ``window``; beyond that the contact is locked out;
* each code allows ``max_attempts`` guesses, then it is burned and the contact locked;
* codes expire after ``ttl`` and are single-use;
* responses never reveal whether the number belongs to an account.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import OtpAttempt

_PHONE = re.compile(r"^\+?[0-9]{10,15}$")


class OtpSender(Protocol):
    async def send(self, phone: str, code: str) -> None: ...


@dataclass
class FakeOtpSender:
    """Test/dev sender. Keeps codes in process memory only; never logs them."""

    sent: dict[str, str] = field(default_factory=dict)

    async def send(self, phone: str, code: str) -> None:
        self.sent[phone] = code


@dataclass(frozen=True)
class OtpLimits:
    ttl: timedelta
    max_attempts: int
    max_requests: int
    window: timedelta
    lockout: timedelta


class OtpLockedError(Exception):
    pass


def normalise_phone(raw: str) -> str | None:
    p = re.sub(r"[\s-]", "", raw)
    if not _PHONE.match(p):
        return None
    digits = p.lstrip("+")
    # Indian numbers without country code: assume +91 so one person = one hash.
    return "+91" + digits if len(digits) == 10 else "+" + digits


def contact_hash(pepper: bytes, phone: str) -> str:
    return hmac.new(pepper, b"otp-contact:" + phone.encode(), hashlib.sha256).hexdigest()


def _code_hash(pepper: bytes, chash: str, code: str) -> str:
    return hmac.new(pepper, f"otp-code:{chash}:{code}".encode(), hashlib.sha256).hexdigest()


async def _locked(s: AsyncSession, chash: str, now: datetime) -> bool:
    row = (
        await s.execute(
            select(OtpAttempt.id).where(
                OtpAttempt.contact_hash == chash, OtpAttempt.locked_until > now
            )
        )
    ).first()
    return row is not None


async def request_code(
    s: AsyncSession,
    sender: OtpSender,
    pepper: bytes,
    phone: str,
    *,
    known: bool,
    now: datetime,
    limits: OtpLimits,
) -> None:
    """Issue a code. Raises OtpLockedError when over the limit. For unknown numbers the
    same work is done but nothing is sent (no account-existence oracle)."""
    chash = contact_hash(pepper, phone)
    if await _locked(s, chash, now):
        raise OtpLockedError
    recent = (
        await s.execute(
            select(func.count())
            .select_from(OtpAttempt)
            .where(OtpAttempt.contact_hash == chash, OtpAttempt.created_at > now - limits.window)
        )
    ).scalar_one()
    if recent >= limits.max_requests:
        s.add(
            OtpAttempt(
                contact_hash=chash,
                code_hash="-",
                created_at=now,
                expires_at=now,
                consumed_at=now,
                locked_until=now + limits.lockout,
            )
        )
        await s.commit()
        raise OtpLockedError
    code = f"{secrets.randbelow(1_000_000):06d}"
    s.add(
        OtpAttempt(
            contact_hash=chash,
            code_hash=_code_hash(pepper, chash, code),
            created_at=now,
            expires_at=now + limits.ttl,
        )
    )
    await s.commit()
    if known:
        await sender.send(phone, code)


async def verify_code(
    s: AsyncSession, pepper: bytes, phone: str, code: str, *, now: datetime, limits: OtpLimits
) -> bool:
    """True once for the right code. Wrong guesses count against the latest code."""
    chash = contact_hash(pepper, phone)
    if await _locked(s, chash, now):
        raise OtpLockedError
    row = (
        await s.execute(
            select(OtpAttempt)
            .where(
                OtpAttempt.contact_hash == chash,
                OtpAttempt.consumed_at.is_(None),
                OtpAttempt.expires_at > now,
            )
            .order_by(OtpAttempt.created_at.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    ok = code.isdigit() and hmac.compare_digest(row.code_hash, _code_hash(pepper, chash, code))
    if ok:
        row.consumed_at = now  # single use
        await s.commit()
        return True
    row.attempts += 1
    if row.attempts >= limits.max_attempts:
        row.consumed_at = now  # burn the code
        row.locked_until = now + limits.lockout
        await s.commit()
        raise OtpLockedError
    await s.commit()
    return False
