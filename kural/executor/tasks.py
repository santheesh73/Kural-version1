"""Celery worker entrypoint. The worker process holds only PUBLIC keys for tokens."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from celery import Celery
from celery.signals import worker_process_init
from prometheus_client import start_http_server
from redis.asyncio import Redis
from sqlalchemy import select

from kural.audit.store import DbAudit
from kural.contracts.events import RunEvent
from kural.contracts.receipt import Receipt
from kural.contracts.skill import Skill
from kural.core.clock import SystemClock
from kural.core.config import get_settings
from kural.core.errors import KuralError
from kural.core.i18n import t
from kural.core.logging import configure_logging, run_id_var
from kural.core.observability import RUN_SECONDS, RUNS, setup_tracing
from kural.core.redaction import sensitive_values
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.db.models import ReceiptRow, Run, RunStep
from kural.db.session import sessionmaker
from kural.executor.channels import RedisChannels
from kural.executor.drift import record_drift
from kural.executor.driver import PlaywrightDriver
from kural.executor.engine import EngineConfig, RunResult, StepEngine
from kural.executor.runner import browser_page
from kural.guard.allowlist import read_allowlist
from kural.guard.tokens import RedisNonceStore
from kural.profile.service import resolve_slots
from kural.skills.repository import latest_published

log = logging.getLogger("kural.executor")
settings = get_settings()
celery_app = Celery("kural", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True, worker_prefetch_multiplier=1, task_always_eager=settings.celery_eager
)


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
        run = await s.get(Run, uuid.UUID(run_id))
        assert run is not None and run.skill_id is not None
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

    async def repair(step_id: str, reason: str) -> None:
        async with sm() as s2, s2.begin():
            await record_drift(
                s2,
                skill_id=ls.skill.id,
                version=ls.skill.version,
                step_id=step_id,
                run_id=run.id,
                reason=reason,
            )

    blocked: list[str] = []
    cfg = EngineConfig(
        user_id=str(run.user_id),
        run_id=run_id,
        public_ring=KeyRing.parse(st.guard_public_keys, expected_len=32),
        nonces=RedisNonceStore(redis),
        clock=SystemClock(),
        confirm_timeout_s=st.confirm_timeout_s,
        secret_timeout_s=st.secret_timeout_s,
    )
    try:
        async with browser_page(
            ls.skill,
            proxy_url=st.proxy_url,
            chromium_path=st.chromium_path,
            host_rules=st.browser_host_rules,
            blocked=blocked,
        ) as page:
            result = await StepEngine(
                ls.skill,
                ls.skill.version,
                slots,
                PlaywrightDriver(page),
                channels,
                audit,
                cfg,
                repair=repair,
            ).run()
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


@celery_app.task(name="kural.cleanup_receipts")  # type: ignore[untyped-decorator]
def cleanup_receipts() -> None:
    """TODO: schedule via celery beat; deletes receipts past expires_at."""

    async def _go() -> None:
        from sqlalchemy import delete

        async with sessionmaker()() as s, s.begin():
            await s.execute(delete(ReceiptRow).where(ReceiptRow.expires_at < datetime.now(UTC)))

    asyncio.run(_go())
