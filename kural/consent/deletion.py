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
