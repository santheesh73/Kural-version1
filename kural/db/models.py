"""SQLAlchemy 2.0 models. PII columns hold ciphertext only; last4 is the only plaintext hint."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from kural.core.ids import new_id


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _pk()
    display_name: Mapped[str] = mapped_column(String(100))
    lang: Mapped[str] = mapped_column(String(2), default="ta")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    # Erasure leaves a tombstone row (FKs from runs/audit stay valid, no PII remains).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # HMAC of the OTP fallback phone number: lookup without storing the number.
    login_phone_hash: Mapped[str | None] = mapped_column(String(64), unique=True)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    # WebAuthn credential (passkey) — public material only.
    credential_id: Mapped[str | None] = mapped_column(String(512), unique=True)
    public_key: Mapped[str | None] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()
    # Hash of the client-held device key: refresh tokens only work from this device.
    key_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id"))
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # One row per refresh token. Rows of one login share family_id (also the access
    # token's "sid"); presenting a rotated token revokes the whole family.
    family_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    refresh_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    csrf_hash: Mapped[str | None] = mapped_column(String(64))
    # Time of the last passkey/OTP check (drives re-auth for sensitive changes).
    auth_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("user_id", "field_name"),)
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    field_name: Mapped[str] = mapped_column(String(64))
    ciphertext: Mapped[str] = mapped_column(Text)
    key_version: Mapped[int] = mapped_column(Integer)
    last4: Mapped[str] = mapped_column(String(4))
    updated_at: Mapped[datetime] = _ts()


class Guardian(Base):
    __tablename__ = "guardians"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    helper_contact_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    pairing_code_hash: Mapped[str | None] = mapped_column(String(64))
    scopes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = _ts()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Encrypted helper contact (phone / push endpoint); the hash allows lookup without
    # decrypting. paired_at is set only after the voice-confirmed pairing completes.
    contact_ciphertext: Mapped[str | None] = mapped_column(Text)
    paired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Pairing: pending -> helper_verified (code + WhatsApp OTP) -> active (user's voice
    # yes) -> revoked. Attempts are capped; the code expires.
    contact_last4: Mapped[str | None] = mapped_column(String(4))
    pairing_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pairing_attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Encrypted Web Push subscription (helper's browser); never returned by the API.
    push_ciphertext: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(2), default="ta")


class SkillRow(Base):
    __tablename__ = "skills"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    yaml: Mapped[str] = mapped_column(Text)
    signature: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Two-person publishing: the reviewer must differ from the author (enforced in the
    # publish service; solo-dev override is dev-only and audited).
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    skill_id: Mapped[str | None] = mapped_column(String(64))
    skill_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="queued")
    lang: Mapped[str] = mapped_column(String(2), default="ta")
    # Slots proposed by the planner, encrypted (may contain user-said PII).
    slots_ciphertext: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    block_reason: Mapped[str | None] = mapped_column(String(200))


class RunStep(Base):
    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "step_id"),)
    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[str] = mapped_column(String(64))
    risk: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    token_nonce: Mapped[str | None] = mapped_column(String(64))
    # All nonces consumed for this step (user + guardian for irreversible steps).
    token_nonces: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    repaired: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = _ts()


class ReceiptRow(Base):
    __tablename__ = "receipts"
    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    skill_id: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))
    # Full receipt JSON is encrypted: it may contain masked-but-personal context.
    body_ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    ts: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(16))
    event_type: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(String(40), index=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
    # 1 = unkeyed hash (rows from before the keyed chain), 2 = keyed (audit K-07).
    scheme: Mapped[int] = mapped_column(SmallInteger, default=2, server_default="1")


class RepairQueue(Base):
    __tablename__ = "repair_queue"
    id: Mapped[uuid.UUID] = _pk()
    skill_id: Mapped[str] = mapped_column(String(64))
    skill_version: Mapped[int] = mapped_column(Integer)
    step_id: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id"))
    reason: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    created_at: Mapped[datetime] = _ts()
    # Locators are schema-validated JSON ({role,name}|{label}|{text}|{placeholder}).
    old_locator: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    new_locator: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    # Masked evidence only (accessibility snippet with values replaced).
    evidence: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Consent(Base):
    __tablename__ = "consents"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[str] = mapped_column(String(16))
    granted_at: Mapped[datetime] = _ts()
    channel: Mapped[str] = mapped_column(String(16))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebAuthnCredential(Base):
    __tablename__ = "webauthn_credentials"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id"))
    credential_id: Mapped[str] = mapped_column(String(512), unique=True)
    public_key: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = _ts()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OtpAttempt(Base):
    __tablename__ = "otp_attempts"
    id: Mapped[uuid.UUID] = _pk()
    # Hash of the phone number: attempts are rate-limited per contact without storing it.
    contact_hash: Mapped[str] = mapped_column(String(64), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardianRequest(Base):
    __tablename__ = "guardian_requests"
    id: Mapped[uuid.UUID] = _pk()
    guardian_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("guardians.id"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[str] = mapped_column(String(64))
    values_hash: Mapped[str] = mapped_column(String(64))
    # Hash of the single-use approval link token; the token itself is never stored.
    link_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # approve (approve/deny one step) | secret (type one secret for the user)
    kind: Mapped[str] = mapped_column(String(16), default="approve")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ForgeRecording(Base):
    __tablename__ = "forge_recordings"
    id: Mapped[uuid.UUID] = _pk()
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    target_host: Mapped[str] = mapped_column(String(253))
    start_url: Mapped[str | None] = mapped_column(String(500))
    # Captured steps with typed values already replaced by {placeholders}.
    steps: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(16), default="recording")
    draft_skill_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = _ts()


class DeletionJob(Base):
    __tablename__ = "deletion_jobs"
    id: Mapped[uuid.UUID] = _pk()
    # Not a FK: the user row is tombstoned by this job.
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    requested_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[uuid.UUID] = _pk()
    suite: Mapped[str] = mapped_column(String(32))
    git_sha: Mapped[str | None] = mapped_column(String(40))
    metrics: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()


class RunFile(Base):
    """Encrypted downloads and masked evidence screenshots, deleted at expires_at."""

    __tablename__ = "run_files"
    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(String(16))  # download | drift | handoff
    content_type: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    # AES-GCM ciphertext (field name "run_file:<purpose>" as AAD), base64 text.
    ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


# ---- v2: channels ------------------------------------------------------------------------
class ChannelIdentityRow(Base):
    """A WhatsApp number or phone line linked to an account. Only an HMAC of the channel
    address is stored (``kural.channels.identity.ref_hash``): a lookup key, never the
    number. A phone number alone is not identity: linking needs a passkey session (or an
    assisted onboarding), and phone callers still need their PIN for personal data."""

    __tablename__ = "channel_identities"
    # One active account per channel address: a number can't be linked to two people.
    __table_args__ = (
        Index(
            "uq_channel_identities_active",
            "channel",
            "channel_ref_hash",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    channel: Mapped[str] = mapped_column(String(16))  # whatsapp | phone
    channel_ref_hash: Mapped[str] = mapped_column(String(64))
    # The last 4 digits, so the user can tell their links apart ("WhatsApp ending 4821");
    # like every other value Kural shows, never the full number.
    ref_last4: Mapped[str | None] = mapped_column(String(4))
    verification_method: Mapped[str] = mapped_column(String(24))  # link_code | guardian_assisted
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | revoked
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PhonePin(Base):
    """Phone-channel PIN (Argon2id hash only), with brute-force counters."""

    __tablename__ = "phone_pins"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    pin_hash: Mapped[str] = mapped_column(Text)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # K-14: how many locks in a row (each one longer than the last); a right PIN, a new PIN
    # or a quiet day sets it back to 0.
    lock_strikes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # K-14: when the helper was last told about a lock, so one attack is one message.
    helper_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _ts()


class ChannelMessageRow(Base):
    """Metadata of a channel message, never its words: what came in or went out, when,
    on which channel. Media lives encrypted under ``content_ref`` with the same TTL."""

    __tablename__ = "channel_messages"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    channel: Mapped[str] = mapped_column(String(16))
    channel_ref_hash: Mapped[str] = mapped_column(String(64))
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    kind: Mapped[str] = mapped_column(String(8))  # audio | text | dtmf | media | button
    language: Mapped[str | None] = mapped_column(String(2))
    content_ref: Mapped[str | None] = mapped_column(String(128))
    # HMAC of the provider's message id: replayed webhooks are dropped (idempotency).
    provider_msg_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    received_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class SkillTranslation(Base):
    """One skill text (``speak``, ``on_failure``, a slot's ``ask``…) in Malayalam, Telugu or
    Kannada. Machine or volunteer drafts start ``pending_review``; a native speaker who
    did not draft it reviews it in the Forge (v2 Phase 8). Only reviewed text can go into
    a signed skill's ``languages``/``speak``."""

    __tablename__ = "skill_translations"
    __table_args__ = (
        UniqueConstraint(
            "skill_id", "skill_version", "lang", "field", name="uq_skill_translations_field"
        ),
        CheckConstraint(
            "reviewed_by IS NULL OR drafted_by IS NULL OR reviewed_by <> drafted_by",
            name="ck_skill_translations_not_self_reviewed",
        ),
        CheckConstraint(
            "status IN ('pending_review', 'reviewed', 'rejected')",
            name="ck_skill_translations_status",
        ),
        CheckConstraint("lang IN ('ml', 'te', 'kn')", name="ck_skill_translations_lang"),
    )
    id: Mapped[uuid.UUID] = _pk()
    skill_id: Mapped[str] = mapped_column(String(64), index=True)
    skill_version: Mapped[int] = mapped_column(Integer)
    lang: Mapped[str] = mapped_column(String(2))
    field: Mapped[str] = mapped_column(String(128))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending_review", index=True)
    drafted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class UsageQuota(Base):
    """Per-user (or global, user_id NULL) usage counters for cost and abuse limits."""

    __tablename__ = "usage_quotas"
    __table_args__ = (UniqueConstraint("user_id", "scope", "channel", "period_start"),)
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    scope: Mapped[str] = mapped_column(String(32))  # stt_seconds | tts_chars | call_minutes …
    channel: Mapped[str] = mapped_column(String(16), default="any")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[int] = mapped_column(BigInteger, default=0)


# ---- v2: documents ------------------------------------------------------------------------
class DocumentRow(Base):
    """A document Kural read. The file itself is not kept (parsed, then dropped); only its
    type, page count and grounded fields, until ``retention_until``."""

    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))  # download | upload | photo | whatsapp_media
    mime: Mapped[str] = mapped_column(String(32))
    pages: Mapped[int] = mapped_column(Integer)
    doc_type: Mapped[str] = mapped_column(String(16))
    ocr: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DocumentFactRow(Base):
    """One grounded field: value encrypted (field name ``document:fact`` as AAD), with the
    page and box it came from. Deleted with its document (FK cascade)."""

    __tablename__ = "document_facts"
    id: Mapped[uuid.UUID] = _pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(16))
    page: Mapped[int] = mapped_column(Integer)
    bbox: Mapped[list[float]] = mapped_column(JSONB)
    confidence: Mapped[float] = mapped_column(Float)
    # The value shown/said for this name (one per name); conflicting values are kept too.
    shown: Mapped[bool] = mapped_column(Boolean, default=True)
    conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    value_ciphertext: Mapped[str] = mapped_column(Text)


# ---- v2: reminders ------------------------------------------------------------------------
class ReminderRow(Base):
    """A reminder the user agreed to. The due date comes only from a grounded source (a
    document field or a skill extract named in ``reminder_hints``), never from free text.
    ``what`` is non-personal text (a skill title or a document type)."""

    __tablename__ = "reminders"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    source_kind: Mapped[str] = mapped_column(String(16))  # run | document
    source_ref: Mapped[str] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(32))
    what: Mapped[dict[str, str]] = mapped_column(JSONB)
    due_date: Mapped[date] = mapped_column(Date)
    days_before: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(16))  # push | whatsapp
    lang: Mapped[str] = mapped_column(String(2))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    # How the user agreed (pwa, voice:whatsapp, voice:phone); the consent is per reminder.
    consent_method: Mapped[str] = mapped_column(String(24))
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("user_id", "source_kind", "source_ref", "field"),)


class ReminderDeliveryRow(Base):
    """One send of a reminder. (reminder_id, remind_at) is unique, and a row moves
    pending → sending → sent under a row lock, so a beat tick that runs twice sends once."""

    __tablename__ = "reminder_deliveries"
    id: Mapped[uuid.UUID] = _pk()
    reminder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("reminder_id", "remind_at"),)


class ReminderSettingsRow(Base):
    """Per user: channel, quiet hours (minutes after midnight, IST), weekly digest, and
    the delivery addresses, encrypted. The WhatsApp number is kept only while WhatsApp
    reminders are on (D11); the push subscription only while push is on."""

    __tablename__ = "reminder_settings"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    channel: Mapped[str] = mapped_column(String(16), default="push")
    quiet_start: Mapped[int] = mapped_column(Integer, default=21 * 60)
    quiet_end: Mapped[int] = mapped_column(Integer, default=8 * 60)
    weekly_digest: Mapped[bool] = mapped_column(Boolean, default=False)
    last_digest_on: Mapped[date | None] = mapped_column(Date)
    push_ciphertext: Mapped[str | None] = mapped_column(Text)
    whatsapp_ciphertext: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = _ts()


class SafeWordRow(Base):
    """The user's safe word, said in every reminder so a real Kural message can be told
    from a fake. Encrypted to be said; an HMAC to check it without decrypting."""

    __tablename__ = "safe_words"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    word_hash: Mapped[str] = mapped_column(String(64))
    word_ciphertext: Mapped[str] = mapped_column(Text)
    set_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# ---- v2: form copilot ---------------------------------------------------------------------
class FormSessionRow(Base):
    """A form being filled one question at a time (docs/form-copilot.md). The answers
    live only in ``draft_ciphertext`` (encrypted); attachments are never stored here
    (they wait in Redis, encrypted, for at most a day). The row expires with the draft."""

    __tablename__ = "form_sessions"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    skill_id: Mapped[str] = mapped_column(String(64))
    skill_version: Mapped[int] = mapped_column(Integer)
    lang: Mapped[str] = mapped_column(String(2))
    draft_ciphertext: Mapped[str] = mapped_column(Text)
    # open -> submitted (a run was started) | cancelled | expired
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    answered: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


# ---------------------------------------------------------------- v2 Phase 8: Forge community


class ForgeContributor(Base):
    """A Forge member's public face: a handle (never a name, e-mail or number) and the
    languages they can review. Roles are separate rows (``forge_roles``)."""

    __tablename__ = "forge_contributors"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    handle: Mapped[str] = mapped_column(String(32), unique=True)
    languages: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = _ts()


class ForgeRole(Base):
    """contributor | reviewer | maintainer (admin is ``users.is_admin``). Checked on the
    server on every request, so a revoked role stops working at once."""

    __tablename__ = "forge_roles"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = _ts()


class ForgeSubmission(Base):
    """One skill version submitted to the Forge, with its fixture pages and fake test
    inputs (both scanned for personal data), sandbox report and risk summary."""

    __tablename__ = "forge_submissions"
    id: Mapped[uuid.UUID] = _pk()
    skill_id: Mapped[str] = mapped_column(String(64), index=True)
    skill_version: Mapped[int] = mapped_column(Integer)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    # testing -> in_review | test_failed | pii_found -> published | rejected | withdrawn
    status: Mapped[str] = mapped_column(String(16), default="testing", index=True)
    fixtures: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    test_inputs: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    minutes_claimed: Mapped[int] = mapped_column(Integer, default=0)
    pii_findings: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    risk: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    test_report: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    signed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ForgeReview(Base):
    __tablename__ = "forge_reviews"
    id: Mapped[uuid.UUID] = _pk()
    submission_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("forge_submissions.id"), index=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    verdict: Mapped[str] = mapped_column(String(16))  # approve | changes | reject
    checklist: Mapped[dict[str, bool]] = mapped_column(JSONB, default=dict)
    minutes_confirmed: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = _ts()


class ForgeReport(Base):
    """ "This skill said something wrong / unsafe": from users, for maintainers."""

    __tablename__ = "forge_reports"
    id: Mapped[uuid.UUID] = _pk()
    skill_id: Mapped[str] = mapped_column(String(64), index=True)
    skill_version: Mapped[int | None] = mapped_column(Integer)
    reporter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    resolution: Mapped[str | None] = mapped_column(String(24))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TranslationReview(Base):
    """A native speaker's verdict on one catalogue entry's exact text (bound by sha256).
    ``suggest`` proposes new text, which then needs its own approvals by others."""

    __tablename__ = "translation_reviews"
    id: Mapped[uuid.UUID] = _pk()
    lang: Mapped[str] = mapped_column(String(2), index=True)
    entry: Mapped[str] = mapped_column(String(96), index=True)  # e.g. message:confirm.ask
    text: Mapped[str] = mapped_column(Text)
    text_sha: Mapped[str] = mapped_column(String(64), index=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    verdict: Mapped[str] = mapped_column(String(8))  # approve | reject | suggest
    created_at: Mapped[datetime] = _ts()


class ExploreRun(Base):
    """A read-only explore run (v2 Phase 9) attached to a ``runs`` row whose skill_id is
    ``_explore``. Holds only registry vocabulary (never the request), the path of each
    page read and the link text followed (public page text), and the typed facts with
    ids masked to their last 4."""

    __tablename__ = "explore_runs"
    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), unique=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    origin: Mapped[str] = mapped_column(String(260))
    topics: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # queued -> running -> found | not_found | refused | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    steps: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    facts: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    refused: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    report_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("a11y_reports.id"))
    created_at: Mapped[datetime] = _ts()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class A11yReport(Base):
    """An accessibility audit of a page Kural struggled with (no personal data)."""

    __tablename__ = "a11y_reports"
    id: Mapped[uuid.UUID] = _pk()
    host: Mapped[str] = mapped_column(String(253), index=True)
    url_path: Mapped[str] = mapped_column(String(200))
    trigger: Mapped[str] = mapped_column(String(16))  # drift | captcha | explore
    skill_id: Mapped[str | None] = mapped_column(String(64))
    violations: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    snapshot: Mapped[str] = mapped_column(Text, default="")
    axe_ran: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
