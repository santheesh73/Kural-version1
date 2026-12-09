"""Phone PINs (docs/channels.md): what a caller proves before anything personal.

Caller ID can be spoofed, so a linked number alone never reaches the user's data on a
call. The PIN is:

* 4–6 digits, set only from a recently re-authenticated PWA session;
* stored as an Argon2id hash (never the digits; never logged);
* entered only by DTMF on the call (never spoken, so it isn't in any transcript);
* limited: ``phone_pin_max_attempts`` wrong entries lock it for ``phone_pin_lockout_s``,
  and the user's helper is told (a lockout may mean someone is trying).
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api import guardian_service
from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.db.models import PhonePin
from kural.guardian.notify import Message

# Argon2id with OWASP's minimum (19 MiB, 2 passes): a dumped hash of a 6-digit PIN is
# still guessable offline, so the hash is a backstop; the lockout is the control.
_HASHER = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_PIN = re.compile(r"^\d{4,6}$")
# PINs nobody should use: too easy to guess first.
_WEAK = {"0000", "1111", "1234", "12345", "123456", "000000", "111111", "4321", "654321"}

Result = Literal["ok", "wrong", "locked", "none"]


class PinRejectedError(ValueError):
    pass


def check_shape(pin: str) -> None:
    if not _PIN.match(pin):
        raise PinRejectedError("4 to 6 digits")
    if pin in _WEAK or len(set(pin)) == 1:
        raise PinRejectedError("too easy to guess")


async def set_pin(st: AppState, s: AsyncSession, user_id: uuid.UUID, pin: str) -> None:
    check_shape(pin)
    row = await s.get(PhonePin, user_id)
    h = _HASHER.hash(pin)
    if row is None:
        s.add(PhonePin(user_id=user_id, pin_hash=h, failed_attempts=0))
    else:
        row.pin_hash, row.failed_attempts, row.locked_until = h, 0, None
        row.updated_at = st.clock.now()
    await s.commit()
    await st.audit.append("user", "phone_pin.set", {})


async def status(st: AppState, s: AsyncSession, user_id: uuid.UUID) -> tuple[bool, bool]:
    row = await s.get(PhonePin, user_id)
    if row is None:
        return False, False
    return True, bool(row.locked_until and row.locked_until > st.clock.now())


async def verify(st: AppState, s: AsyncSession, user_id: uuid.UUID, pin: str) -> Result:
    row = (
        await s.execute(select(PhonePin).where(PhonePin.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if row is None:
        return "none"
    now = st.clock.now()
    if row.locked_until and row.locked_until > now:
        return "locked"
    try:
        ok: bool = _HASHER.verify(row.pin_hash, pin)
    except (VerificationError, InvalidHashError):
        ok = False
    if ok:
        row.failed_attempts, row.locked_until = 0, None
        await s.commit()
        await st.audit.append("user", "phone_pin.verified", {})
        return "ok"
    row.failed_attempts += 1
    locked = row.failed_attempts >= st.settings.phone_pin_max_attempts
    if locked:
        row.failed_attempts = 0
        row.locked_until = now + timedelta(seconds=st.settings.phone_pin_lockout_s)
    await s.commit()
    await st.audit.append("system", "phone_pin.failed", {"locked": locked})
    if locked:
        await _tell_helper(st, s, user_id)
        return "locked"
    return "wrong"


async def _tell_helper(st: AppState, s: AsyncSession, user_id: uuid.UUID) -> None:
    g = await guardian_service.current(s, user_id)
    if g is None or g.status != "active":
        return
    summary = Bilingual(
        ta="குரல்: தொலைபேசி PIN பல முறை தவறாக உள்ளிடப்பட்டதால் பூட்டப்பட்டது.",
        en="Kural: the phone PIN was entered wrongly too many times and is now locked.",
    )
    lang: Literal["ta", "en"] = "en" if g.lang == "en" else "ta"
    await guardian_service.notify(st, g, Message(kind="pin_locked", lang=lang, summary=summary))
