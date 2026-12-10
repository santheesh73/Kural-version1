"""Reminders: offers, consent, listing, cancelling, settings and the safe word.

The rules (docs/reminders.md):

* **Grounded dates only.** A due date comes from a document field (``due_date``, read
  with confidence and no conflict) or from a skill extract that the signed skill names
  in ``reminder_hints``. It is read again here, on the server, when the user agrees: a
  client never supplies the date.
* **Consent per reminder.** A reminder exists only after the user said or tapped yes to
  that one offer; how they agreed is stored with it.
* **A safe word first.** No reminder is created until the user has set one, because
  every reminder carries it (so a fake "Kural" message can be told apart).
* Reminders only say things. Nothing here starts a run.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import unicodedata
import uuid
from datetime import date, datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.contracts.receipt import Receipt
from kural.contracts.reminder import (
    ReminderOffer,
    ReminderSettings,
    ReminderSettingsView,
    ReminderView,
)
from kural.db.models import (
    DocumentFactRow,
    DocumentRow,
    ReceiptRow,
    ReminderDeliveryRow,
    ReminderRow,
    ReminderSettingsRow,
    Run,
    SafeWordRow,
)
from kural.documents.explain import UNSURE_BELOW
from kural.guardian.webpush import PushError, Subscription
from kural.reminders import schedule, text
from kural.skills.repository import latest_published

DEFAULT_DAYS_BEFORE = 2
# Document fields that may become reminders.
_DOC_FIELDS = ("due_date",)


class ReminderError(Exception):
    """A reason code the caller turns into words: no_safe_word, too_late, too_many,
    not_found, no_address."""


# ------------------------------------------------------------------ offers


async def _already(s: AsyncSession, user_id: uuid.UUID, what: Bilingual, due: date) -> bool:
    """An active reminder for the same thing and date already exists (a second bill
    lookup, the same letter photographed twice): don't offer another."""
    n = await s.scalar(
        select(func.count())
        .select_from(ReminderRow)
        .where(
            ReminderRow.user_id == user_id,
            ReminderRow.status == "active",
            ReminderRow.due_date == due,
            ReminderRow.what["en"].astext == what.en,
        )
    )
    return bool(n)


async def offer_for_document(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, doc_id: str, *, dedupe: bool = True
) -> ReminderOffer | None:
    try:
        doc = await s.get(DocumentRow, uuid.UUID(doc_id))
    except ValueError:
        return None
    if doc is None or doc.user_id != user_id:
        return None
    rows = await s.scalars(
        select(DocumentFactRow).where(
            DocumentFactRow.document_id == doc.id, DocumentFactRow.name.in_(_DOC_FIELDS)
        )
    )
    facts = list(rows)
    for f in facts:
        # An unsure or conflicting date is never turned into a reminder: the user is
        # already told to check it.
        if not f.shown or f.conflict or f.confidence < UNSURE_BELOW:
            continue
        if any(o.name == f.name and o.id != f.id for o in facts):
            continue
        due = date.fromisoformat(st.cipher.decrypt("document:fact", f.value_ciphertext))
        if due < schedule.today_ist(st.clock.now()):
            return None
        what = text.DOC_WHAT.get(doc.doc_type, text.DOC_WHAT["other"])
        if dedupe and await _already(s, user_id, what, due):
            return None
        return ReminderOffer(
            source_kind="document",
            source_id=str(doc.id),
            field=f.name,
            due_date=due,
            what=what,
            say=text.offer(what, due, DEFAULT_DAYS_BEFORE),
        )
    return None


async def offer_for_run(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, run_id: str, *, dedupe: bool = True
) -> ReminderOffer | None:
    try:
        run = await s.get(Run, uuid.UUID(run_id), populate_existing=True)
    except ValueError:
        return None
    if run is None or run.user_id != user_id or run.status != "succeeded":
        return None
    row = await s.scalar(select(ReceiptRow).where(ReceiptRow.run_id == run.id))
    if row is None:
        return None
    receipt = Receipt.model_validate_json(st.cipher.decrypt("receipt", row.body_ciphertext))
    today = schedule.today_ist(st.clock.now())
    for name, due in sorted(receipt.due_dates.items()):
        if due < today:
            continue
        try:
            ls = await latest_published(s, receipt.skill_id, st.skill_ring, None)
        except Exception:
            return None
        what = text.safe_what(ls.skill.title)
        if dedupe and await _already(s, user_id, what, due):
            return None
        return ReminderOffer(
            source_kind="run",
            source_id=str(run.id),
            field=name,
            due_date=due,
            what=what,
            say=text.offer(what, due, DEFAULT_DAYS_BEFORE),
        )
    return None


async def run_pending(s: AsyncSession, run_id: str) -> bool:
    """The run is still being stored (not yet marked finished, or no receipt yet)."""
    try:
        rid = uuid.UUID(run_id)
    except ValueError:
        return False
    run = await s.get(Run, rid, populate_existing=True)
    if run is None:
        return False
    if run.status in ("queued", "running"):
        return True
    return run.status == "succeeded" and (
        await s.scalar(select(ReceiptRow.id).where(ReceiptRow.run_id == rid)) is None
    )


async def _offer(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, kind: str, source_id: str, field: str
) -> ReminderOffer:
    o = (
        await offer_for_document(st, s, user_id, source_id, dedupe=False)
        if kind == "document"
        else await offer_for_run(st, s, user_id, source_id, dedupe=False)
    )
    if o is None or o.field != field:
        raise ReminderError("not_found")
    return o


# ------------------------------------------------------------------ consent and create


async def create(
    st: AppState,
    s: AsyncSession,
    user_id: uuid.UUID,
    kind: str,
    source_id: str,
    field: str,
    days_before: int,
    consent_method: str,
    lang: str,
    channel: str | None = None,
) -> tuple[ReminderRow, datetime]:
    """The user agreed to this one offer: store it and schedule its first send."""
    if await s.get(SafeWordRow, user_id) is None:
        raise ReminderError("no_safe_word")
    o = await _offer(st, s, user_id, kind, source_id, field)
    active = await s.scalar(
        select(func.count())
        .select_from(ReminderRow)
        .where(ReminderRow.user_id == user_id, ReminderRow.status == "active")
    )
    if (active or 0) >= st.settings.reminders_max_active:
        raise ReminderError("too_many")
    prefs = await _settings_row(s, user_id)
    channel = channel or prefs.channel
    # There must be somewhere to send it: otherwise the user would wait for a reminder
    # that can never come. WhatsApp falls back to push and push to WhatsApp.
    if channel == "whatsapp" and prefs.whatsapp_ciphertext is None:
        channel = "push"
    if channel == "push" and prefs.push_ciphertext is None:
        if prefs.whatsapp_ciphertext is None:
            raise ReminderError("no_address")
        channel = "whatsapp"
    now = st.clock.now()
    first = schedule.first_send(
        now,
        o.due_date,
        days_before,
        st.settings.reminder_hour_ist,
        prefs.quiet_start,
        prefs.quiet_end,
    )
    if first is None:
        raise ReminderError("too_late")
    values = {
        "user_id": user_id,
        "source_kind": o.source_kind,
        "source_ref": o.source_id,
        "field": o.field,
        "what": o.what.model_dump(),
        "due_date": o.due_date,
        "days_before": days_before,
        "channel": channel,
        "lang": "en" if lang == "en" else "ta",
        "status": "active",
        "consent_method": consent_method,
        "consented_at": now,
        "cancelled_at": None,
    }
    # Agreeing again to the same source updates the one reminder (no duplicates).
    stmt = (
        insert(ReminderRow)
        .values(id=uuid.uuid4(), **values)
        .on_conflict_do_update(
            index_elements=["user_id", "source_kind", "source_ref", "field"], set_=values
        )
        .returning(ReminderRow.id)
    )
    rid = (await s.execute(stmt)).scalar_one()
    # A changed schedule replaces any delivery not yet sent.
    await s.execute(
        update(ReminderDeliveryRow)
        .where(
            ReminderDeliveryRow.reminder_id == rid,
            ReminderDeliveryRow.status.in_(("pending", "sending")),
        )
        .values(status="skipped")
    )
    await s.execute(
        insert(ReminderDeliveryRow)
        .values(
            id=uuid.uuid4(),
            reminder_id=rid,
            remind_at=first,
            status="pending",
            attempts=0,
            next_try_at=first,
        )
        .on_conflict_do_update(
            index_elements=["reminder_id", "remind_at"],
            set_={"status": "pending", "attempts": 0, "next_try_at": first},
        )
    )
    row = await s.get(ReminderRow, rid, populate_existing=True)
    assert row is not None
    # Metadata only: which kind of source and when, never the source's content.
    await st.audit.append(
        "user",
        "reminder.created",
        {
            "source": o.source_kind,
            "channel": row.channel,
            "days_before": days_before,
            "consent": consent_method,
        },
    )
    return row, first


# ------------------------------------------------------------------ list and cancel


async def views(st: AppState, s: AsyncSession, user_id: uuid.UUID) -> list[ReminderView]:
    rows = (
        await s.scalars(
            select(ReminderRow)
            .where(ReminderRow.user_id == user_id, ReminderRow.status != "cancelled")
            .order_by(ReminderRow.due_date)
        )
    ).all()
    out = []
    for r in rows:
        nxt = await s.scalar(
            select(func.min(ReminderDeliveryRow.next_try_at)).where(
                ReminderDeliveryRow.reminder_id == r.id,
                ReminderDeliveryRow.status.in_(("pending", "sending")),
            )
        )
        out.append(
            ReminderView(
                id=str(r.id),
                source_kind=r.source_kind,
                what=Bilingual(**r.what),
                due_date=r.due_date,
                days_before=r.days_before,
                channel=r.channel,
                status=r.status,
                next_send_at=nxt,
                created_at=r.created_at,
            )
        )
    return out


async def cancel(st: AppState, s: AsyncSession, user_id: uuid.UUID, reminder_id: str) -> None:
    try:
        rid = uuid.UUID(reminder_id)
    except ValueError as e:
        raise ReminderError("not_found") from e
    n = await _cancel(s, user_id, st.clock.now(), ReminderRow.id == rid)
    if not n:
        raise ReminderError("not_found")
    await st.audit.append("user", "reminder.cancelled", {"count": 1})


async def cancel_all(st: AppState, s: AsyncSession, user_id: uuid.UUID) -> int:
    n = await _cancel(s, user_id, st.clock.now())
    if n:
        await st.audit.append("user", "reminder.cancelled", {"count": n})
    return n


async def _cancel(s: AsyncSession, user_id: uuid.UUID, now: datetime, *where: object) -> int:
    ids = (
        await s.scalars(
            update(ReminderRow)
            .where(ReminderRow.user_id == user_id, ReminderRow.status == "active", *where)  # type: ignore[arg-type]
            .values(status="cancelled", cancelled_at=now)
            .returning(ReminderRow.id)
        )
    ).all()
    if ids:
        await s.execute(
            update(ReminderDeliveryRow)
            .where(
                ReminderDeliveryRow.reminder_id.in_(ids),
                ReminderDeliveryRow.status.in_(("pending", "sending")),
            )
            .values(status="skipped")
        )
    return len(ids)


# ------------------------------------------------------------------ settings


async def _settings_row(s: AsyncSession, user_id: uuid.UUID) -> ReminderSettingsRow:
    row = await s.get(ReminderSettingsRow, user_id)
    if row is None:
        row = ReminderSettingsRow(
            user_id=user_id,
            channel="push",
            quiet_start=21 * 60,
            quiet_end=8 * 60,
            weekly_digest=False,
        )
        s.add(row)
        await s.flush()
    return row


async def settings_view(s: AsyncSession, user_id: uuid.UUID) -> ReminderSettingsView:
    row = await _settings_row(s, user_id)
    return ReminderSettingsView(
        channel=row.channel,
        quiet_start=schedule.hhmm(row.quiet_start),
        quiet_end=schedule.hhmm(row.quiet_end),
        weekly_digest=row.weekly_digest,
        safe_word_set=await s.get(SafeWordRow, user_id) is not None,
        push_on=row.push_ciphertext is not None,
        whatsapp_on=row.whatsapp_ciphertext is not None,
    )


async def save_settings(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, body: ReminderSettings
) -> None:
    row = await _settings_row(s, user_id)
    row.channel = body.channel
    row.quiet_start = schedule.parse_hhmm(body.quiet_start)
    row.quiet_end = schedule.parse_hhmm(body.quiet_end)
    row.weekly_digest = body.weekly_digest
    row.updated_at = st.clock.now()
    await st.audit.append("user", "reminder.settings", {"channel": body.channel})


async def set_push(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, raw: dict[str, object] | None
) -> None:
    row = await _settings_row(s, user_id)
    if raw is None:
        row.push_ciphertext = None
        return
    try:
        Subscription.parse(raw)
    except PushError as e:
        raise ReminderError("bad_subscription") from e
    row.push_ciphertext = st.cipher.encrypt("reminder:push", json.dumps(raw))


async def set_whatsapp(
    st: AppState, s: AsyncSession, user_id: uuid.UUID, number: str | None
) -> None:
    """Keep the WhatsApp number (encrypted) so reminders can reach it (D11). Set only
    from a verified WhatsApp conversation of a linked number; cleared with None."""
    row = await _settings_row(s, user_id)
    row.whatsapp_ciphertext = (
        st.cipher.encrypt("reminder:whatsapp", number) if number is not None else None
    )


# ------------------------------------------------------------------ safe word


def normalise_word(word: str) -> str:
    """One to three words of letters (Tamil vowel signs are marks, so check categories:
    a regex \\w would refuse them)."""
    w = " ".join(unicodedata.normalize("NFC", word).split())
    if not 3 <= len(w) <= 32 or len(w.split()) > 3:
        raise ReminderError("bad_safe_word")
    if unicodedata.category(w[0])[0] != "L" or any(
        c != " " and unicodedata.category(c)[0] not in "LM" for c in w
    ):
        raise ReminderError("bad_safe_word")
    return w


def _word_hash(st: AppState, user_id: uuid.UUID, word: str) -> str:
    msg = f"safe-word:{user_id}:{word.casefold()}".encode()
    return hmac.new(st.settings.audit_pepper.encode(), msg, hashlib.sha256).hexdigest()


async def set_safe_word(st: AppState, s: AsyncSession, user_id: uuid.UUID, word: str) -> None:
    w = normalise_word(word)
    values = {
        "word_hash": _word_hash(st, user_id, w),
        "word_ciphertext": st.cipher.encrypt("safe_word", w),
        "set_at": st.clock.now(),
    }
    await s.execute(
        insert(SafeWordRow)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=["user_id"], set_=values)
    )
    await st.audit.append("user", "reminder.safe_word_set", {})


async def check_safe_word(st: AppState, s: AsyncSession, user_id: uuid.UUID, word: str) -> bool:
    row = await s.get(SafeWordRow, user_id)
    if row is None:
        return False
    try:
        w = normalise_word(word)
    except ReminderError:
        return False
    return hmac.compare_digest(row.word_hash, _word_hash(st, user_id, w))


async def safe_word(st: AppState, s: AsyncSession, user_id: uuid.UUID) -> str | None:
    row = await s.get(SafeWordRow, user_id)
    return st.cipher.decrypt("safe_word", row.word_ciphertext) if row else None
