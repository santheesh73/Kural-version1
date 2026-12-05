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
    Consent,
    DeletionJob,
    Device,
    Guardian,
    GuardianRequest,
    OtpAttempt,
    ReceiptRow,
    Run,
    RunFile,
    Session,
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
