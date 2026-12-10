"""Worker side of an explore run: browse read-only, speak grounded facts, keep a receipt,
and file an accessibility report when Kural couldn't find its way."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy import select

from kural.a11y.axe import clean, scan_html
from kural.a11y.store import record
from kural.audit.store import DbAudit
from kural.contracts.common import Bilingual
from kural.contracts.events import RunEvent
from kural.contracts.receipt import Receipt, ReceiptAction
from kural.contracts.skill import Action, Risk
from kural.core.config import get_settings
from kural.core.i18n import t
from kural.core.logging import run_id_var
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.db.models import ExploreRun, ReceiptRow, Run
from kural.db.session import sessionmaker
from kural.documents.explain import UngroundedError, masked
from kural.executor.channels import RedisChannels
from kural.explore.browse import Refused, read_only_page
from kural.explore.navigator import words_of
from kural.explore.reader import spoken
from kural.explore.registry import Site, load_registry
from kural.explore.runner import STRUGGLES, Budget, ExploreResult, explore

log = logging.getLogger("kural.explore")
EXPLORE_SKILL = "_explore"  # never a real skill id: those start with a letter
# Outcomes that mean "Kural struggled with this site": worth an accessibility report.


def with_site(msg: Bilingual, site: Bilingual) -> Bilingual:
    return Bilingual(ta=msg.ta.format(site=site.ta), en=msg.en.format(site=site.en))


async def run_explore_fail_closed(run_id: str) -> str:
    try:
        return await run_explore(run_id)
    except Exception as e:
        log.exception("explore crashed")
        st = get_settings()
        sm = sessionmaker()
        async with sm() as s, s.begin():
            run = await s.get(Run, uuid.UUID(run_id))
            if run is not None and run.status in ("queued", "running"):
                run.status, run.block_reason, run.ended_at = (
                    "failed",
                    "internal_error",
                    datetime.now(UTC),
                )
            ex = (
                await s.execute(select(ExploreRun).where(ExploreRun.run_id == uuid.UUID(run_id)))
            ).scalar_one_or_none()
            if ex is not None and ex.status in ("queued", "running"):
                ex.status, ex.ended_at = "failed", datetime.now(UTC)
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


async def run_explore(run_id: str) -> str:
    run_id_var.set(run_id)
    st = get_settings()
    sm = sessionmaker()
    redis = Redis.from_url(st.redis_url)
    audit = DbAudit(sm, st.audit_pepper.encode())
    channels = RedisChannels(redis)
    try:
        async with sm() as s, s.begin():
            run = await s.get(Run, uuid.UUID(run_id), with_for_update=True)
            ex = (
                await s.execute(select(ExploreRun).where(ExploreRun.run_id == uuid.UUID(run_id)))
            ).scalar_one_or_none()
            if run is None or ex is None or run.status != "queued":
                return run.status if run else "missing"
            run.status, ex.status = "running", "running"
            origin, topics = ex.origin, list(ex.topics)
        sites = load_registry(
            st.explore_registry_path, KeyRing.parse(st.skill_public_keys, expected_len=32)
        )
        site = next((x for x in sites if x.origin == origin), None)
        started = datetime.now(UTC)
        await channels.emit(RunEvent(type="run.started", run_id=run_id))
        if site is None:
            # The registry changed since the offer: nothing to look at.
            res, refused, report_id = ExploreResult(outcome="failed"), Refused(), None
        else:
            await channels.emit(
                RunEvent(
                    type="progress.say",
                    run_id=run_id,
                    speak=with_site(t("explore.looking"), site.name),
                )
            )
            res, refused, report_id = await _browse(site, topics, run_id, channels)
        say = _say(res, site)
        if res.outcome == "found":
            await channels.emit(RunEvent(type="result.ready", run_id=run_id, speak=say))
        elif res.outcome == "cancelled":
            await channels.emit(RunEvent(type="run.cancelled", run_id=run_id, speak=say))
        else:
            await channels.emit(
                RunEvent(
                    type="run.blocked", run_id=run_id, reason="explore_" + res.outcome, speak=say
                )
            )
        await channels.emit(RunEvent(type="run.finished", run_id=run_id))
        await _persist(run_id, res, refused, report_id, say, started)
        await audit.append(
            "executor",
            "explore.finished",
            {
                "origin": origin,
                "outcome": res.outcome,
                "pages": len(res.steps),
                "refused": len(refused.items),
            },
            run_id=run_id,
        )
        return res.outcome
    finally:
        await redis.aclose()


async def _browse(
    site: Site, topics: list[str], run_id: str, channels: RedisChannels
) -> tuple[ExploreResult, Refused, uuid.UUID | None]:
    s_ = get_settings()
    refused = Refused()
    topic = {w for tp in topics for w in words_of(tp)}
    budget = Budget(s_.explore_max_pages, s_.explore_time_s, s_.explore_max_chars)
    report_id: uuid.UUID | None = None
    async with read_only_page(
        site.origin,
        proxy_url=s_.proxy_url,
        chromium_path=s_.chromium_path,
        host_rules=s_.browser_host_rules,
        refused=refused,
    ) as reader:
        res = await explore(reader, site, topic, budget, lambda: channels.cancelled(run_id))
        if res.outcome in STRUGGLES and res.struggle_path is not None:
            try:
                html = await reader.html_without_scripts()
                raw = await scan_html(html, reader.url(), chromium_path=s_.chromium_path)
            except Exception as e:  # a report is best effort
                log.warning("explore a11y capture failed: %s", type(e).__name__)
                raw = None
            async with sessionmaker()() as s, s.begin():
                rep = await record(
                    s,
                    host=site.host,
                    url_path=res.struggle_path,
                    trigger="explore",
                    skill_id=None,
                    violations=clean(raw, keep_targets=True) if raw is not None else None,
                    snapshot=res.struggle_snapshot,
                    now=datetime.now(UTC),
                )
                report_id = rep.id
    return res, refused, report_id


def _say(res: ExploreResult, site: Site | None) -> Bilingual:
    name = site.name if site else Bilingual(ta="அந்தத் தளம்", en="that site")
    if res.outcome == "cancelled":
        return t("run.cancelled")
    if res.outcome == "found" and res.facts is not None:
        try:
            return spoken(name, res.facts)
        except UngroundedError:
            res.outcome = "not_found"  # never say a number no field supports
    return with_site(t("explore.not_found"), name)


async def _persist(
    run_id: str,
    res: ExploreResult,
    refused: Refused,
    report_id: uuid.UUID | None,
    say: Bilingual,
    started: datetime,
) -> None:
    s_ = get_settings()
    cipher = FieldCipher(KeyRing.parse(s_.field_encryption_keys, expected_len=32))
    status: Literal["succeeded", "cancelled", "failed"] = (
        "succeeded"
        if res.outcome == "found"
        else "cancelled"
        if res.outcome == "cancelled"
        else "failed"
    )
    now = datetime.now(UTC)
    receipt = Receipt(
        run_id=run_id,
        skill_id=EXPLORE_SKILL,
        started_at=started,
        ended_at=now,
        outcome=status,
        spoken_summary=say,
        actions=[
            ReceiptAction(step_id=f"page_{i + 1}", action=Action.GOTO, risk=Risk.READ)
            for i in range(len(res.steps))
        ],
        skill_version=1,  # explore follows no skill; receipts need a version
        expires_at=now + timedelta(days=s_.receipt_retention_days),
    )
    async with sessionmaker()() as s, s.begin():
        run = await s.get(Run, uuid.UUID(run_id))
        ex = (
            await s.execute(select(ExploreRun).where(ExploreRun.run_id == uuid.UUID(run_id)))
        ).scalar_one()
        assert run is not None
        run.status, run.ended_at = status, now
        run.block_reason = None if status == "succeeded" else f"explore_{res.outcome}"[:200]
        ex.status, ex.ended_at, ex.report_id = res.outcome, now, report_id
        ex.steps = [{"path": x.path, "via": x.via} for x in res.steps]
        ex.facts = (
            [{"name": f.name, "type": f.type, "value": masked(f)} for f in res.facts.fields]
            if res.facts is not None and res.outcome == "found"
            else []
        )
        ex.refused = [{"method": m, "origin": o} for m, o in refused.items[:50]]
        s.add(
            ReceiptRow(
                run_id=run.id,
                user_id=run.user_id,
                skill_id=EXPLORE_SKILL,
                outcome=status,
                body_ciphertext=cipher.encrypt("receipt", receipt.model_dump_json()),
                expires_at=now + timedelta(days=s_.receipt_retention_days),
            )
        )
