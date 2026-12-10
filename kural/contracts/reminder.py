"""v2 reminder contracts (docs/reminders.md)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict

ReminderChannel = Literal["push", "whatsapp"]
ReminderStatus = Literal["active", "done", "cancelled", "failed", "expired"]
SourceKind = Literal["run", "document"]


class ReminderOffer(Strict):
    """A due date Kural found in a run result or a document, offered as a reminder.
    The date is read again on the server when the user agrees, never taken from here."""

    source_kind: SourceKind
    source_id: str
    field: str
    due_date: date
    what: Bilingual
    say: Bilingual


class CreateReminder(Strict):
    source_kind: SourceKind
    source_id: str = Field(min_length=8, max_length=64)
    field: str = Field(default="due_date", pattern=r"^[a-z][a-z0-9_]{1,31}$")
    days_before: int = Field(default=2, ge=0, le=7)


class ReminderView(Strict):
    id: str
    source_kind: SourceKind
    what: Bilingual
    due_date: date
    days_before: int
    channel: ReminderChannel
    status: ReminderStatus
    next_send_at: datetime | None
    created_at: datetime


class ReminderSettings(Strict):
    channel: ReminderChannel = "push"
    # Quiet hours, IST, "HH:MM". Equal start and end: no quiet hours.
    quiet_start: str = Field(default="21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    quiet_end: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekly_digest: bool = False


class ReminderSettingsView(ReminderSettings):
    safe_word_set: bool
    push_on: bool
    # Set only from a WhatsApp conversation (the number is never typed into the app).
    whatsapp_on: bool


class SafeWordIn(Strict):
    # One to three short words, letters only (Tamil or Latin). Said in every reminder.
    word: str = Field(min_length=3, max_length=32)


class PushSubscriptionIn(Strict):
    # The browser's PushSubscription.toJSON(); checked by kural.guardian.webpush.
    subscription: dict[str, Any]
