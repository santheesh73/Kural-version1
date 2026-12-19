"""Celery worker entrypoint. The worker process holds only PUBLIC keys for tokens."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from celery import Celery
from celery.signals import worker_process_init
from prometheus_client import start_http_server
from redis.asyncio import Redis
from sqlalchemy import select

from kural.a11y.store import record as record_a11y
from kural.audit.store import DbAudit
from kural.consent.deletion import erase_user, pending_jobs
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.receipt import Receipt
from kural.contracts.skill import Skill, host_of
from kural.core.clock import SystemClock
from kural.core.config import get_settings
from kural.core.errors import KuralError, PolicyError
from kural.core.i18n import t
from kural.core.logging import configure_logging, run_id_var
from kural.core.observability import RUN_SECONDS, RUNS, setup_tracing
from kural.core.profile import self_check
from kural.core.redaction import sensitive_values
from kural.core.safety import enforce_component_secrets, enforce_production_safety
from kural.core.schedule import BEAT_SCHEDULE, MAINTENANCE_QUEUE, MAINTENANCE_TASKS
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.db.models import (
    ChannelMessageRow,
    DocumentRow,
    FormSessionRow,
    GuardianRequest,
    OtpAttempt,
    ReceiptRow,
    Run,
    RunFile,
    RunStep,
)
from kural.db.models import Session as SessionRow
from kural.db.session import sessionmaker
from kural.executor.channels import RUN_FILE_FIELD, RedisChannels, k_file
from kural.executor.drift import record_drift
from kural.executor.driver import PlaywrightDriver
from kural.executor.engine import EngineConfig, RunResult, StepEngine
from kural.executor.politeness import cache_get, cache_key, cache_put, cacheable, site_slot
from kural.executor.runner import browser_page
from kural.guard.allowlist import read_allowlist
from kural.guard.tokens import RedisNonceStore
from kural.profile.service import resolve_slots
from kural.skills.repository import latest_published

log = logging.getLogger("kural.executor")
settings = get_settings()
# Local profile: the worker refuses to start with a cloud provider configured too.
self_check(settings)
# Production: the same start-up refusal as the API (kural/core/safety.py, audit K-03).
enforce_production_safety(settings, "worker")


def _component() -> str:
    """Which executor process this is. A `celery ... worker` command line is a worker even
    if KURAL_COMPONENT was forgotten, so a missing label can never switch the secret check
    off; plain imports (tests, tooling) are not checked."""
    if settings.kural_component:
        return settings.kural_component
    return "worker" if "worker" in sys.argv[1:] else ""


# Refuse to start a worker that holds the API's secrets (audit K-01). This runs at import,
# in every environment: Celery's own start-up signals catch and log handler exceptions, so
# a check hooked there would only print a warning and the worker would carry on.
if _component():
    enforce_component_secrets(settings, _component())
celery_app = Celery("kural", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True, worker_prefetch_multiplier=1, task_always_eager=settings.celery_eager
)
# Retention and account erasure run on their own queue, in their own container with its
# own database role (docs/security-controls.md, K-01): the browser worker can never be
# asked to delete user data and has no right to.
celery_app.conf.task_routes = {name: {"queue": MAINTENANCE_QUEUE} for name in MAINTENANCE_TASKS}


@worker_process_init.connect  # type: ignore[untyped-decorator,unused-ignore]
def _observability(**_: object) -> None:
    if settings.worker_metrics_port:
        # One browser task per worker container (concurrency=1; scale with replicas),
        # so a single process owns the metrics registry.
        start_http_server(settings.worker_metrics_port)
    setup_tracing(f"{settings.otel_service_name}-worker", settings.otel_exporter_otlp_endpoint)


@celery_app.task(name="kural.run_skill")  # type: ignore[untyped-decorator]
def run_skill(run_id: str) -> str:
    configure_logging()
    return asyncio.run(_execute_fail_closed(run_id))


async def _resolve_slots(skill: Skill, run: Run, cipher: FieldCipher) -> dict[str, str]:
    run_slots: dict[str, str] = (
        json.loads(cipher.decrypt("run_slots", run.slots_ciphertext or ""))
        if run.slots_ciphertext
        else {}
    )
    sm = sessionmaker()
    async with sm() as s:
        return await resolve_slots(s, cipher, skill, run.user_id, run_slots)


async def _execute_fail_closed(run_id: str) -> str:
    """Never leave a run hanging in 'running': any unexpected error ends it, audited.

    The exception text goes only to the audit log (type name) and the server log; the
    user hears the generic bilingual error line.
    """
    try:
        return await execute_run(run_id)
    except Exception as e:
        log.exception("run crashed")
        st = get_settings()
        sm = sessionmaker()
        async with sm() as s, s.begin():
            run = await s.get(Run, uuid.UUID(run_id))
            if run is not None and run.status in ("queued", "running"):
                run.status = "failed"
                run.block_reason = "internal_error"
                run.ended_at = datetime.now(UTC)
        await DbAudit(sm, st.audit_pepper.encode()).append(
            "executor", "run.crashed", {"error": type(e).__name__}, run_id=run_id
        )
        redis = Redis.from_url(st.redis_url)
        try:
            await RedisChannels(redis).emit(
                RunEvent(
                    type="run.blocked",
                    run_id=run_id,
                    reason="internal_error",
                    speak=t("error.generic"),
                )
            )
        finally:
            await redis.aclose()
        return "failed"


async def execute_run(run_id: str) -> str:
    run_id_var.set(run_id)
    st = get_settings()
    sm = sessionmaker()
    redis = Redis.from_url(st.redis_url)
    audit = DbAudit(sm, st.audit_pepper.encode())
    cipher = FieldCipher(KeyRing.parse(st.field_encryption_keys, expected_len=32))
    skill_ring = KeyRing.parse(st.skill_public_keys, expected_len=32)
    channels = RedisChannels(redis)
    async with sm() as s:
        # Row lock: a concurrent POST /runs/{id}/cancel either lands before we start
        # (and we never open the browser) or after (and the engine sees the cancel flag).
        run = await s.get(Run, uuid.UUID(run_id), with_for_update=True)
        assert run is not None and run.skill_id is not None
        if run.status != "queued":
            await s.commit()
            await redis.aclose()
            return run.status
        try:
            ls = await latest_published(
                s, run.skill_id, skill_ring, read_allowlist(st.proxy_allowlist_path)
            )
        except KuralError as e:
            run.status, run.block_reason = "blocked", "skill_not_runnable"
            await s.commit()
            await audit.append("executor", "run.blocked", {"reason": str(e)}, run_id=run_id)
            await redis.aclose()
            return "blocked"
        run.status, run.skill_version = "running", ls.skill.version
        for st_ in ls.skill.steps:
            s.add(RunStep(run_id=run.id, step_id=st_.id, risk=st_.risk))
        await s.commit()

    slots = await _resolve_slots(ls.skill, run, cipher)

    async def repair(step_id: str, reason: str, evidence: dict[str, object]) -> None:
        loc = ls.skill.step(step_id).locator
        async with sm() as s2, s2.begin():
            await record_drift(
                s2,
                skill_id=ls.skill.id,
                version=ls.skill.version,
                step_id=step_id,
                run_id=run.id,
                reason=reason,
                old_locator=loc.model_dump(exclude_none=True) if loc else None,
                evidence=evidence,
            )

    async def a11y(
        trigger: str, step_id: str, violations: list[dict[str, Any]] | None, ev: dict[str, object]
    ) -> None:
        # A report meant for the site owner: rule-level results and the (scrubbed) path
        # only. The live page can show the user's own details, so its tree is not kept.
        host = host_of(next(s.url for s in ls.skill.steps if s.url))
        async with sm() as s4, s4.begin():
            await record_a11y(
                s4,
                host=host,
                url_path=str(ev.get("url_path", "")),
                trigger=trigger,
                skill_id=ls.skill.id,
                violations=violations,
                snapshot="",
                now=datetime.now(UTC),
            )

    user_id = str(run.user_id)

    async def store(data: bytes, ctype: str, purpose: str) -> str:
        # Encrypted at rest; downloads and CAPTCHA challenges live minutes, evidence
        # lives as long as receipts.
        ttl = (
            timedelta(minutes=st.download_ttl_minutes)
            if purpose in ("download", "captcha")
            else timedelta(days=st.receipt_retention_days)
        )
        async with sm() as s3, s3.begin():
            row = RunFile(
                run_id=run.id,
                user_id=run.user_id,
                purpose=purpose,
                content_type=ctype,
                size=len(data),
                ciphertext=cipher.encrypt(f"run_file:{purpose}", base64.b64encode(data).decode()),
                expires_at=datetime.now(UTC) + ttl,
            )
            s3.add(row)
            await s3.flush()
            return str(row.id)

    async def file_source(slot: str) -> bytes | None:
        # Single use: the attachment leaves Redis the moment it is read (GETDEL).
        raw = await redis.getdel(k_file(run_id, slot))
        if not raw:
            return None
        text = raw.decode() if isinstance(raw, bytes) else str(raw)
        return base64.b64decode(cipher.decrypt(RUN_FILE_FIELD, text))

    blocked: list[str] = []
    cfg = EngineConfig(
        user_id=user_id,
        run_id=run_id,
        public_ring=KeyRing.parse(st.guard_public_keys, expected_len=32),
        nonces=RedisNonceStore(redis),
        clock=SystemClock(),
        confirm_timeout_s=st.confirm_timeout_s,
        secret_timeout_s=st.secret_timeout_s,
        captcha_timeout_s=st.captcha_timeout_s,
        heartbeat_s=st.progress_heartbeat_s,
        step_delay_s=st.step_delay_ms / 1000,
        file_source=file_source,
    )
    ckey = (
        cache_key(st.audit_pepper.encode(), user_id, ls.skill, slots)
        if cacheable(ls.skill)
        else None
    )
    try:
        cached = await cache_get(redis, cipher, ckey) if ckey else None
        if cached is not None:
            result = await _replay_cached(ls.skill, run_id, cached, channels, audit)
        else:
            host = host_of(next(s.url for s in ls.skill.steps if s.url))
            async with (
                site_slot(redis, host, st.site_lock_wait_s),
                browser_page(
                    ls.skill,
                    proxy_url=st.proxy_url,
                    chromium_path=st.chromium_path,
                    host_rules=st.browser_host_rules,
                    blocked=blocked,
                ) as page,
            ):
                result = await StepEngine(
                    ls.skill,
                    ls.skill.version,
                    slots,
                    PlaywrightDriver(page),
                    channels,
                    audit,
                    cfg,
                    repair=repair,
                    a11y=a11y,
                    store=store,
                ).run()
            if ckey and result.outcome == "succeeded" and result.speak:
                await cache_put(
                    redis,
                    cipher,
                    ckey,
                    {"speak": result.speak.model_dump(), "extracted": result.extracted},
                )
    except PolicyError as e:
        # site_busy and similar: a clear, spoken "try again" rather than a crash.
        result = RunResult("blocked", started_at=datetime.now(UTC), reason=str(e))
        result.ended_at = datetime.now(UTC)
        await audit.append("executor", "run.blocked", {"reason": str(e)}, run_id=run_id)
        await channels.emit(
            RunEvent(type="run.blocked", run_id=run_id, reason=str(e), speak=t("site.busy"))
        )
    finally:
        for v in slots.values():
            sensitive_values.discard(v)
        slots.clear()
    if blocked:
        await audit.append(
            "executor", "egress.blocked", {"hosts": sorted(set(blocked))}, run_id=run_id
        )
    await _persist(run_id, ls.skill, result, cipher)
    await redis.aclose()
    return result.outcome


async def _replay_cached(
    skill: Skill, run_id: str, cached: dict[str, object], channels: RedisChannels, audit: DbAudit
) -> RunResult:
    """Same events a live read would produce, without touching the site again."""
    now = datetime.now(UTC)
    speak = Bilingual.model_validate(cached["speak"])
    extracted = {str(k): str(v) for k, v in dict(cached["extracted"]).items()}  # type: ignore[call-overload]
    await channels.emit(RunEvent(type="run.started", run_id=run_id))
    await channels.emit(RunEvent(type="result.ready", run_id=run_id, speak=speak, data=extracted))
    await channels.emit(RunEvent(type="run.finished", run_id=run_id))
    await audit.append("executor", "run.cache_hit", {"skill_id": skill.id}, run_id=run_id)
    return RunResult("succeeded", started_at=now, ended_at=now, extracted=extracted, speak=speak)


def _due_dates(skill: Skill, result: RunResult) -> dict[str, date]:
    """Only extracts the signed skill names in ``reminder_hints`` (date-typed by the
    schema), only from a run that succeeded, only if they parse as ISO dates."""
    if result.outcome != "succeeded":
        return {}
    out: dict[str, date] = {}
    for name in skill.reminder_hints:
        try:
            out[name] = date.fromisoformat(result.extracted.get(name, ""))
        except ValueError:
            continue
    return out


async def _persist(run_id: str, skill: Skill, result: RunResult, cipher: FieldCipher) -> None:
    st = get_settings()
    sm = sessionmaker()
    # On failure speak the skill's own plain-text on_failure line: the internal reason
    # stays in the audit log and is never read out (it may name page internals).
    summary = result.speak or skill.on_failure
    RUNS.labels(skill.id, result.outcome).inc()
    if result.ended_at:
        RUN_SECONDS.labels(skill.id).observe((result.ended_at - result.started_at).total_seconds())
    receipt = Receipt(
        run_id=run_id,
        skill_id=skill.id,
        started_at=result.started_at,
        ended_at=result.ended_at or datetime.now(UTC),
        outcome=result.outcome,
        spoken_summary=summary,
        actions=result.actions,
        skill_version=skill.version,
        expires_at=datetime.now(UTC) + timedelta(days=get_settings().receipt_retention_days),
        screenshot_refs=result.screenshot_refs,
        due_dates=_due_dates(skill, result),
    )
    async with sm() as s, s.begin():
        run = await s.get(Run, uuid.UUID(run_id))
        assert run is not None
        run.status = result.outcome
        run.block_reason = (result.reason or "")[:200] or None
        run.ended_at = datetime.now(UTC)
        passed = {a.step_id for a in result.actions}
        for rs in (await s.execute(select(RunStep).where(RunStep.run_id == run.id))).scalars():
            rs.status = (
                "passed"
                if rs.step_id in passed
                else ("blocked" if result.outcome == "blocked" else "pending")
            )
        s.add(
            ReceiptRow(
                run_id=run.id,
                user_id=run.user_id,
                skill_id=skill.id,
                outcome=result.outcome,
                body_ciphertext=cipher.encrypt("receipt", receipt.model_dump_json()),
                expires_at=datetime.now(UTC) + timedelta(days=st.receipt_retention_days),
            )
        )


# Every table with an expiry column is either swept below or named here with the reason it is
# not (audit K-12). tests/unit/test_retention_coverage.py compares this with the models, so a
# new expiry column cannot be added without a decision.
SWEPT_TABLES: frozenset[str] = frozenset(
    {
        "receipts",
        "run_files",
        "channel_messages",
        "documents",
        "form_sessions",
        "otp_attempts",
        "sessions",
        "guardian_requests",
    }
)
EXPIRY_NOT_SWEPT: dict[str, str] = {
    "guardians": "pairing_expires_at only bounds the pairing window; the row is the helper "
    "link itself and is deleted when the user revokes it or erases the account",
}
# A guardian request is kept a week past its expiry so a late click on an old link still shows
# "this request has expired" rather than "unknown"; it holds hashes only, no personal data.
GUARDIAN_REQUEST_GRACE = timedelta(days=7)


async def purge_expired() -> dict[str, int]:
    """Delete everything past its expiry: receipts, run files (downloads, screenshots),
    channel message metadata, documents (their facts cascade), form drafts, and the login
    records that only matter while live (OTP attempts, sessions, guardian requests)."""
    from sqlalchemy import delete, or_

    now = datetime.now(UTC)
    async with sessionmaker()() as s, s.begin():
        files = await s.execute(delete(RunFile).where(RunFile.expires_at < now))
        receipts = await s.execute(delete(ReceiptRow).where(ReceiptRow.expires_at < now))
        messages = await s.execute(
            delete(ChannelMessageRow).where(ChannelMessageRow.expires_at < now)
        )
        documents = await s.execute(delete(DocumentRow).where(DocumentRow.retention_until < now))
        # A form draft past its expiry goes with its (encrypted) answers.
        forms = await s.execute(delete(FormSessionRow).where(FormSessionRow.expires_at < now))
        # An OTP attempt is kept while it still locks a contact out (rate limit), never longer.
        otp = await s.execute(
            delete(OtpAttempt).where(
                OtpAttempt.expires_at < now,
                or_(OtpAttempt.locked_until.is_(None), OtpAttempt.locked_until < now),
            )
        )
        # An expired session's tokens are already refused; its row (token hashes) has no use.
        sessions = await s.execute(delete(SessionRow).where(SessionRow.expires_at < now))
        requests = await s.execute(
            delete(GuardianRequest).where(GuardianRequest.expires_at < now - GUARDIAN_REQUEST_GRACE)
        )
    return {
        "run_files": int(files.rowcount or 0),  # type: ignore[attr-defined]  # CursorResult
        "receipts": int(receipts.rowcount or 0),  # type: ignore[attr-defined]
        "channel_messages": int(messages.rowcount or 0),  # type: ignore[attr-defined]
        "documents": int(documents.rowcount or 0),  # type: ignore[attr-defined]
        "form_sessions": int(forms.rowcount or 0),  # type: ignore[attr-defined]
        "otp_attempts": int(otp.rowcount or 0),  # type: ignore[attr-defined]
        "sessions": int(sessions.rowcount or 0),  # type: ignore[attr-defined]
        "guardian_requests": int(requests.rowcount or 0),  # type: ignore[attr-defined]
    }


@celery_app.task(name="kural.cleanup_receipts")  # type: ignore[untyped-decorator]
def cleanup_receipts() -> dict[str, int]:
    return asyncio.run(purge_expired())


async def process_deletion(job_id: str | None = None) -> int:
    """Erase one queued account (or every queued one, for the beat sweep). Idempotent."""
    st = get_settings()
    sm = sessionmaker()
    audit = DbAudit(sm, st.audit_pepper.encode())
    async with sm() as s:
        ids = [uuid.UUID(job_id)] if job_id else await pending_jobs(s)
    done = 0
    for jid in ids:
        async with sm() as s, s.begin():
            counts = await erase_user(s, jid, datetime.now(UTC))
        if counts:
            done += 1
            # Counts only: which tables were cleared, never what was in them.
            await audit.append("system", "account.erased", {"job": str(jid), **counts})
    return done


@celery_app.task(name="kural.delete_user")  # type: ignore[untyped-decorator]
def delete_user(job_id: str) -> int:
    return asyncio.run(process_deletion(job_id))


@celery_app.task(name="kural.sweep_deletions")  # type: ignore[untyped-decorator]
def sweep_deletions() -> int:
    # Safety net: a job whose dispatch was lost is still erased within minutes.
    return asyncio.run(process_deletion())


@celery_app.task(name="kural.publish_audit_head")  # type: ignore[untyped-decorator]
def publish_audit_head() -> int:
    """Write the audit log's current head to the log and the anchor file (audit K-07)."""
    from pathlib import Path

    from kural.audit.anchor import publish_head

    path = get_settings().audit_anchor_path
    head = asyncio.run(publish_head(sessionmaker(), Path(path) if path else None))
    return head.seq if head else 0


# Retention runs every 5 minutes (downloads expire after 15): the schedule lives in
# kural/core/schedule.py, run by `celery beat` (kural/executor/beat.py, no secrets).
celery_app.conf.beat_schedule = BEAT_SCHEDULE


@celery_app.task(name="kural.repair_probe")  # type: ignore[untyped-decorator]
def repair_probe(item_id: str) -> str:
    from kural.executor.probe import probe_repair

    configure_logging()
    return asyncio.run(probe_repair(item_id))


@celery_app.task(name="kural.forge_sandbox")  # type: ignore[untyped-decorator]
def forge_sandbox(submission_id: str) -> str:
    # Routed to the "forge" queue: its worker has no egress network and no keys.
    from kural.forge.sandbox import run_job

    configure_logging()
    return asyncio.run(run_job(submission_id))


@celery_app.task(name="kural.explore_run")  # type: ignore[untyped-decorator]
def explore_run(run_id: str) -> str:
    from kural.explore.task import run_explore_fail_closed

    return asyncio.run(run_explore_fail_closed(run_id))
