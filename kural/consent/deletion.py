"""Account erasure ("right to be forgotten"), run by the worker for a DeletionJob.

What goes: profile values, passkeys, devices, sessions, guardians (and their requests),
receipts, stored files, consent rows, OTP attempts for the login phone, and the
encrypted slots of past runs. What stays: a tombstone ``users`` row (so foreign keys
from runs and the hash-chained audit log stay valid) and run rows stripped of anything
personal. The audit log holds no PII by construction, so it is kept intact (tamper
evidence must survive erasure).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from kural.db.models import (
    ChannelIdentityRow,
    ChannelMessageRow,
    Consent,
    DeletionJob,
    Device,
    DocumentRow,
    ExploreRun,
    ForgeContributor,
    ForgeRecording,
    ForgeReport,
    ForgeRole,
    FormSessionRow,
    Guardian,
    GuardianRequest,
    OtpAttempt,
    PhonePin,
    ReceiptRow,
    ReminderRow,
    ReminderSettingsRow,
    Run,
    RunFile,
    SafeWordRow,
    Session,
    UsageQuota,
    User,
    WebAuthnCredential,
)
from kural.profile.service import erase_all

# Every column that points at a user, and what erasure does about it (audit K-13). A test
# (tests/unit/test_erasure_coverage.py) compares this with the database models, so a new
# user-linked table cannot be added without a decision here.
ERASED: dict[str, str] = {
    "channel_identities.user_id": "deleted (every linked number)",
    "channel_messages.user_id": "deleted",
    "consents.user_id": "deleted",
    "devices.user_id": "deleted",
    "documents.user_id": "deleted (facts cascade)",
    "explore_runs.user_id": "deleted",
    "forge_contributors.user_id": "deleted (handle, languages)",
    "forge_recordings.author_id": "deleted (a recording is the author's own draft capture)",
    "forge_reports.reporter_id": "set to NULL (the report itself stays)",
    "forge_roles.user_id": "deleted",
    "form_sessions.user_id": "deleted (encrypted answers)",
    "guardians.user_id": "deleted (their requests first)",
    "phone_pins.user_id": "deleted",
    "profiles.user_id": "deleted",
    "receipts.user_id": "deleted",
    "reminder_settings.user_id": "deleted",
    "reminders.user_id": "deleted (deliveries cascade)",
    "run_files.user_id": "deleted",
    "runs.user_id": "kept, with the slots and block reason scrubbed",
    "safe_words.user_id": "deleted",
    "sessions.user_id": "deleted",
    "usage_quotas.user_id": "deleted",
    "webauthn_credentials.user_id": "deleted",
}
# Kept on purpose: provenance of a PUBLISHED skill or a review decision. They point at the
# tombstone `users` row, which has no name, phone or handle once erased, and nothing in them
# is personal data (skill text and fixtures pass the PII scan before submission).
KEPT: dict[str, str] = {
    "forge_reports.resolved_by": "who closed a report; the account is anonymised",
    "forge_reviews.reviewer_id": "record of who approved a skill; the account is anonymised",
    "forge_roles.granted_by": "who granted another person's role; the account is anonymised",
    "forge_submissions.author_id": "authorship of a submitted skill; the account is anonymised",
    "forge_submissions.signed_by": "who signed a skill; the account is anonymised",
    "repair_queue.reviewer_id": "who reviewed a repair; the account is anonymised",
    "skill_translations.drafted_by": "translation provenance; the account is anonymised",
    "skill_translations.reviewed_by": "translation review record; the account is anonymised",
    "skills.author_id": "authorship of a published skill; the account is anonymised",
    "skills.reviewer_id": "reviewer of a published skill; the account is anonymised",
    "translation_reviews.reviewer_id": "translation review record; the account is anonymised",
}


async def erase_user(s: AsyncSession, job_id: uuid.UUID, now: datetime) -> dict[str, int]:
    job = await s.get(DeletionJob, job_id, with_for_update=True)
    if job is None or job.status == "done":
        return {}
    uid = job.user_id
    user = await s.get(User, uid, with_for_update=True)
    counts: dict[str, int] = {}

    async def rm(name: str, stmt: object) -> None:
        res = await s.execute(stmt)  # type: ignore[call-overload]
        counts[name] = int(res.rowcount or 0)

    guardian_ids = select(Guardian.id).where(Guardian.user_id == uid)
    await rm(
        "guardian_requests",
        delete(GuardianRequest).where(GuardianRequest.guardian_id.in_(guardian_ids)),
    )
    await rm("guardians", delete(Guardian).where(Guardian.user_id == uid))
    counts["profiles"] = await erase_all(s, uid)
    await rm("passkeys", delete(WebAuthnCredential).where(WebAuthnCredential.user_id == uid))
    await rm("sessions", delete(Session).where(Session.user_id == uid))
    await rm("devices", delete(Device).where(Device.user_id == uid))
    await rm("receipts", delete(ReceiptRow).where(ReceiptRow.user_id == uid))
    await rm("files", delete(RunFile).where(RunFile.user_id == uid))
    await rm("consents", delete(Consent).where(Consent.user_id == uid))
    # v2 channels: unlinking every WhatsApp number and phone line means the account can
    # no longer be reached by them at all (an unlinked address gets "not linked").
    await rm(
        "channel_identities", delete(ChannelIdentityRow).where(ChannelIdentityRow.user_id == uid)
    )
    await rm("phone_pins", delete(PhonePin).where(PhonePin.user_id == uid))
    await rm("channel_messages", delete(ChannelMessageRow).where(ChannelMessageRow.user_id == uid))
    await rm("usage_quotas", delete(UsageQuota).where(UsageQuota.user_id == uid))
    # Document facts go with their documents (FK ON DELETE CASCADE).
    await rm("documents", delete(DocumentRow).where(DocumentRow.user_id == uid))
    # Reminders (deliveries cascade), their settings (push subscription, WhatsApp number)
    # and the safe word.
    await rm("reminders", delete(ReminderRow).where(ReminderRow.user_id == uid))
    await rm(
        "reminder_settings", delete(ReminderSettingsRow).where(ReminderSettingsRow.user_id == uid)
    )
    await rm("safe_words", delete(SafeWordRow).where(SafeWordRow.user_id == uid))
    # Form drafts hold answers (encrypted); attachments in Redis expire within a day.
    await rm("form_sessions", delete(FormSessionRow).where(FormSessionRow.user_id == uid))
    # Forge: the handle, languages and roles go; reports lose their reporter. Reviews and
    # submissions stay (they are the record of who checked a published skill) but now
    # point at an anonymised account with no handle.
    await rm("forge_roles", delete(ForgeRole).where(ForgeRole.user_id == uid))
    await rm("forge_contributors", delete(ForgeContributor).where(ForgeContributor.user_id == uid))
    # A contributor's recordings (steps with typed values already replaced by placeholders)
    # are theirs alone: gone with the account (K-13).
    await rm("forge_recordings", delete(ForgeRecording).where(ForgeRecording.author_id == uid))
    await rm(
        "forge_reports",
        update(ForgeReport).where(ForgeReport.reporter_id == uid).values(reporter_id=None),
    )
    # Explore runs: what was looked up for this user (masked facts) goes with them.
    await rm("explore_runs", delete(ExploreRun).where(ExploreRun.user_id == uid))
    if user is not None and user.login_phone_hash:
        await rm("otp", delete(OtpAttempt).where(OtpAttempt.contact_hash == user.login_phone_hash))
    await rm(
        "runs_scrubbed",
        update(Run).where(Run.user_id == uid).values(slots_ciphertext=None, block_reason=None),
    )
    if user is not None:
        user.display_name = "deleted"
        user.login_phone_hash = None
        user.is_admin = False
        user.deleted_at = now
    job.status = "done"
    job.completed_at = now
    job.detail = dict(counts)
    return counts


async def pending_jobs(s: AsyncSession) -> list[uuid.UUID]:
    rows = await s.execute(select(DeletionJob.id).where(DeletionJob.status == "queued"))
    return [r for (r,) in rows.all()]
