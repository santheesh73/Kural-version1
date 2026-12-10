"""Sending reminders: a once-a-minute tick in the API process.

Why the API and not a Celery beat job in the worker: the worker hosts the sandboxed
browser and holds as few secrets as possible. Sending a reminder needs the WhatsApp
token and the Web Push key, which already live in the API (Guard) process. The tick is
safe to run in several API replicas at once:

* each due delivery is **claimed** under ``FOR UPDATE SKIP LOCKED`` and moved to
  ``sending`` with a 10-minute claim before anything is sent, so two ticks never send the
  same row; a claim left by a crashed sender lapses and the row is retried (a reminder
  can then arrive twice, never zero times);
* a failed send is retried with backoff, then marked ``failed``;
* inside the user's quiet hours a delivery is moved to the end of them, not sent;
* the WhatsApp number is used only while it is still an active link of this user.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.channels import identity
from kural.channels.base import Lang
from kural.contracts.common import Bilingual
from kural.core.observability import REMINDERS
from kural.db.models import (
    ReminderDeliveryRow,
    ReminderRow,
    ReminderSettingsRow,
    SafeWordRow,
)
from kural.guardian.notify import Contact, Message
from kural.guardian.webpush import PushError, Subscription
from kural.reminders import schedule, text

log = logging.getLogger(__name__)
_BATCH = 50
_TICK_S = 60


async def _number(
    st: AppState, s: AsyncSession, row: ReminderSettingsRow, user_id: uuid.UUID
) -> str | None:
    """The stored WhatsApp number, if it is still this user's active link. A number that
    was unlinked (or now belongs to someone else) is forgotten here."""
    if row.whatsapp_ciphertext is None:
        return None
    number = st.cipher.decrypt("reminder:whatsapp", row.whatsapp_ciphertext)
    ref_h = identity.ref_hash(st.settings.audit_pepper, "whatsapp", number)
    if await identity.resolve(s, "whatsapp", ref_h) != user_id:
        row.whatsapp_ciphertext = None
        return None
    return number


async def _push(st: AppState, row: ReminderSettingsRow, lang: str, body: str) -> bool | None:
    if row.push_ciphertext is None or st.reminder_push is None:
        return None
    try:
        sub = Subscription.parse(
            json.loads(st.cipher.decrypt("reminder:push", row.push_ciphertext))
        )
    except (PushError, ValueError):
        return None
    msg = Message(
        kind="reminder", lang="en" if lang == "en" else "ta", summary=Bilingual(ta=body, en=body)
    )
    return await st.reminder_push.send(Contact(push=sub), msg)


async def send_to_user(
    st: AppState,
    s: AsyncSession,
    user_id: uuid.UUID,
    channel: str,
    lang: str,
    body: str,
    template: tuple[str, list[str]],
) -> tuple[str, bool] | None:
    """Send ``body`` on the user's channel (WhatsApp falls back to push). Returns the
    channel used and whether it went, or None if the user has no address at all."""
    prefs = await s.get(ReminderSettingsRow, user_id)
    if prefs is None:
        return None
    wl: Lang = "en" if lang == "en" else "ta"
    if channel == "whatsapp" and st.whatsapp is not None:
        number = await _number(st, s, prefs, user_id)
        if number is not None:
            # Inside the 24-hour window a session text; outside it the approved template.
            ok = await st.whatsapp.send_reminder(
                number, body, wl
            ) or await st.whatsapp.send_template(number, template[0], wl, template[1])
            return "whatsapp", ok
    pushed = await _push(st, prefs, lang, body)
    return None if pushed is None else ("push", pushed)


async def _claim(st: AppState, now: datetime) -> list[uuid.UUID]:
    async with st.sm() as s, s.begin():
        rows = (
            await s.scalars(
                select(ReminderDeliveryRow)
                .join(ReminderRow, ReminderRow.id == ReminderDeliveryRow.reminder_id)
                .where(
                    ReminderDeliveryRow.status.in_(("pending", "sending")),
                    ReminderDeliveryRow.next_try_at <= now,
                    ReminderRow.status == "active",
                )
                .order_by(ReminderDeliveryRow.next_try_at)
                .limit(_BATCH)
                .with_for_update(of=ReminderDeliveryRow, skip_locked=True)
            )
        ).all()
        claimed = []
        for d in rows:
            r = await s.get(ReminderRow, d.reminder_id)
            prefs = await s.get(ReminderSettingsRow, r.user_id) if r else None
            if r is None:
                continue
            if schedule.today_ist(now) > r.due_date:
                # Downtime, quiet hours or retries pushed it past the due day: a late
                # "it's due" message only confuses, so it expires unsent.
                d.status, r.status = "expired", "expired"
                continue
            if prefs and schedule.in_quiet(now, prefs.quiet_start, prefs.quiet_end):
                # Quiet hours: move it, don't send it.
                d.next_try_at = schedule.next_allowed(now, prefs.quiet_start, prefs.quiet_end)
                d.status = "pending"
                continue
            d.status, d.attempts = "sending", d.attempts + 1
            d.next_try_at = now + schedule.CLAIM
            claimed.append(d.id)
        return claimed


async def _deliver_one(st: AppState, delivery_id: uuid.UUID, now: datetime) -> str:
    async with st.sm() as s, s.begin():
        d = await s.get(ReminderDeliveryRow, delivery_id)
        r = await s.get(ReminderRow, d.reminder_id) if d else None
        if d is None or r is None or d.status != "sending" or r.status != "active":
            return "skipped"
        word_row = await s.get(SafeWordRow, r.user_id)
        if word_row is None:
            # No safe word (it can't be removed, but be strict): never send without it.
            d.status = "failed"
            r.status = "failed"
            outcome, channel = "no_safe_word", r.channel
        else:
            word = st.cipher.decrypt("safe_word", word_row.word_ciphertext)
            what = Bilingual(**r.what)
            body = text.reminder(word, what, r.due_date, r.lang)
            date_words = text.spoken_date(r.due_date, r.lang)
            params = [word, what.ta if r.lang == "ta" else what.en, date_words]
            sent = await send_to_user(
                st, s, r.user_id, r.channel, r.lang, body, ("kural_reminder", params)
            )
            channel = sent[0] if sent else r.channel
            if sent is None:
                d.status, r.status, outcome = "failed", "failed", "no_address"
            elif sent[1]:
                d.status, d.sent_at, r.status, outcome = "sent", now, "done", "sent"
            else:
                wait = schedule.backoff(d.attempts)
                if wait is None or d.attempts >= st.settings.reminder_max_attempts:
                    d.status, r.status, outcome = "failed", "failed", "failed"
                else:
                    d.status, d.next_try_at, outcome = "pending", now + wait, "retry"
        REMINDERS.labels(channel, outcome).inc()
    # Outside the transaction: the audit chain has its own. Metadata only.
    if outcome in ("sent", "failed", "no_address", "no_safe_word"):
        await st.audit.append(
            "system",
            f"reminder.{'sent' if outcome == 'sent' else 'failed'}",
            {"channel": channel, "reason": outcome},
        )
    return outcome


async def tick(st: AppState, now: datetime | None = None) -> dict[str, int]:
    """Send what is due now. Safe to call from several processes at once."""
    now = now or st.clock.now()
    counts: dict[str, int] = {}
    for did in await _claim(st, now):
        outcome = await _deliver_one(st, did, now)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


async def digest_tick(st: AppState, now: datetime | None = None) -> int:
    """Monday from 09:00 IST: one list of the next two weeks' due dates, for users who
    turned the digest on and have any. Once per Monday (``last_digest_on``)."""
    now = now or st.clock.now()
    today = schedule.today_ist(now)
    sent = 0
    async with st.sm() as s, s.begin():
        users = (
            await s.scalars(
                select(ReminderSettingsRow)
                .where(ReminderSettingsRow.weekly_digest.is_(True))
                .with_for_update(skip_locked=True)
            )
        ).all()
        for prefs in users:
            if not schedule.digest_due(now, prefs.last_digest_on):
                continue
            if schedule.in_quiet(now, prefs.quiet_start, prefs.quiet_end):
                continue
            prefs.last_digest_on = today
            items = await _upcoming(s, prefs.user_id, today)
            word_row = await s.get(SafeWordRow, prefs.user_id)
            if not items or word_row is None:
                continue
            word = st.cipher.decrypt("safe_word", word_row.word_ciphertext)
            lang = items[0][2]
            body = text.digest(word, [(w, d) for w, d, _ in items], lang)
            listed = "; ".join(
                f"{(w.ta if lang == 'ta' else w.en)}, {text.spoken_date(d, lang)}"
                for w, d, _ in items
            )
            res = await send_to_user(
                st,
                s,
                prefs.user_id,
                prefs.channel,
                lang,
                body,
                ("kural_reminder_digest", [word, listed]),
            )
            if res and res[1]:
                sent += 1
            REMINDERS.labels(res[0] if res else prefs.channel, "digest").inc()
    return sent


async def _upcoming(
    s: AsyncSession, user_id: uuid.UUID, today: date
) -> list[tuple[Bilingual, date, str]]:
    rows = (
        await s.scalars(
            select(ReminderRow)
            .where(
                ReminderRow.user_id == user_id,
                ReminderRow.status == "active",
                ReminderRow.due_date >= today,
                ReminderRow.due_date <= today + timedelta(days=schedule.DIGEST_DAYS),
            )
            .order_by(ReminderRow.due_date)
        )
    ).all()
    return [(Bilingual(**r.what), r.due_date, r.lang) for r in rows]


async def loop(st: AppState) -> None:
    """Started with the API. One replica ticks at a time (a short Redis lock); the row
    claims above keep it correct even if two do."""
    while True:
        try:
            if await st.redis.set("reminders:tick", 1, nx=True, ex=_TICK_S - 5):
                await tick(st)
                await digest_tick(st)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("reminder tick failed")
        await asyncio.sleep(_TICK_S)
