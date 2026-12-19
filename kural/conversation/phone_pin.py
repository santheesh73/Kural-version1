"""Phone PINs (docs/channels.md): what a caller proves before anything personal.

Caller ID can be spoofed, so a linked number alone never reaches the user's data on a
call. The PIN is:

* exactly 6 digits when set (K-14: a 4-digit PIN falls to a leaked hash in seconds; PINs
  set before this rule keep working until the user changes them), set only from a
  recently re-authenticated PWA session;
* stored as an Argon2id hash (never the digits; never logged);
* entered only by DTMF on the call (never spoken, so it isn't in any transcript);
* limited: ``phone_pin_max_attempts`` wrong entries lock it. The first lock is short; each
  lock in a row lasts twice as long, up to a cap. The user's helper is told (a lockout
  may mean someone is trying), once per window, not once per lock.

Why the lock is per account and not per caller (K-14): the only thing a call tells us
about its source is the caller number, and that is exactly what a spoofer copies. A lock
keyed on the number therefore never separates the attacker from the owner, and a lock
keyed on nothing would let a spoofer guess without limit. So the lock stays on the account,
and the harm of a spoofed lock is kept small instead: the first lock lasts minutes, it
stops only the phone channel (the app, WhatsApp and the helper are untouched), and the
owner can end it at once by setting a new PIN in the app.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from itertools import pairwise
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
PIN_LENGTH = 6
_PIN = re.compile(r"^\d{6}$")

Result = Literal["ok", "wrong", "locked", "none"]


class PinRejectedError(ValueError):
    pass


def _too_easy(pin: str) -> bool:
    """Same digit, a run up or down (123456, 654321, 456789), or a short block repeated
    (121212, 123123): the first things anyone tries."""
    if len(set(pin)) == 1:
        return True
    steps = {int(b) - int(a) for a, b in pairwise(pin)}
    if steps in ({1}, {-1}):
        return True
    return any(pin == pin[:n] * (len(pin) // n) for n in (2, 3))


def check_shape(pin: str) -> None:
    if not _PIN.match(pin):
        raise PinRejectedError(f"{PIN_LENGTH} digits")
    if _too_easy(pin):
        raise PinRejectedError("too easy to guess")


async def set_pin(st: AppState, s: AsyncSession, user_id: uuid.UUID, pin: str) -> None:
    check_shape(pin)
    row = await s.get(PhonePin, user_id)
    h = _HASHER.hash(pin)
    if row is None:
        s.add(PhonePin(user_id=user_id, pin_hash=h, failed_attempts=0))
    else:
        row.pin_hash, row.failed_attempts, row.locked_until = h, 0, None
        # A new PIN set from the signed-in app is the owner ending any lock: back to a
        # clean slate, and the next attack is news to the helper again.
        row.lock_strikes, row.helper_notified_at = 0, None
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
        row.failed_attempts, row.locked_until, row.lock_strikes = 0, None, 0
        await s.commit()
        await st.audit.append("user", "phone_pin.verified", {})
        return "ok"
    row.failed_attempts += 1
    locked = row.failed_attempts >= st.settings.phone_pin_max_attempts
    tell = False
    if locked:
        row.failed_attempts = 0
        row.lock_strikes = _strikes_now(st, row, now)
        row.locked_until = now + timedelta(seconds=lock_seconds(st, row.lock_strikes))
        row.lock_strikes += 1
        window = timedelta(seconds=st.settings.phone_pin_helper_window_s)
        tell = row.helper_notified_at is None or now - row.helper_notified_at >= window
        if tell:
            row.helper_notified_at = now
    await s.commit()
    await st.audit.append(
        "system", "phone_pin.failed", {"locked": locked, "strikes": row.lock_strikes}
    )
    if tell:
        await _tell_helper(st, s, user_id)
    return "locked" if locked else "wrong"


def lock_seconds(st: AppState, strikes: int) -> int:
    """How long a lock lasts after ``strikes`` locks in a row: base, 2x, 4x ... capped."""
    cfg = st.settings
    return min(cfg.phone_pin_lockout_s << min(strikes, 30), cfg.phone_pin_lockout_max_s)


def _strikes_now(st: AppState, row: PhonePin, now: datetime) -> int:
    """Strikes still counted: a quiet stretch since the last lock ended forgets them, so a
    slip months ago does not make today's lock long."""
    quiet = timedelta(seconds=st.settings.phone_pin_strike_decay_s)
    if row.locked_until is not None and now - row.locked_until > quiet:
        return 0
    return row.lock_strikes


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
