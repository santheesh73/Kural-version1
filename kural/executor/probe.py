"""Re-check a repair proposal in a fresh browser context, before any human sees it as
"verified".

Why this is safe to run automatically:
- Only for skills whose every step is ``read``: nothing is typed into a form that
  submits, nothing is paid, so no confirmation token exists or is needed (the engine
  would refuse a write step without one anyway).
- The skill is the *signed, published* version, re-verified on load; only the one step's
  locator is swapped for the proposal, and the result is re-validated against the skill
  schema (semantic locators only, hosts in the allowlist).
- It replays the drifted run's own read with that run's slots (same user, same site,
  read-only), in a fresh browser context through the egress proxy, with the normal
  per-site politeness slot. No event reaches the user's run channel; no receipt.
- Anything else (write/irreversible skills, a deleted run) is left for a human:
  ``needs_manual_check``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis

from kural.audit.chain import MemoryAudit
from kural.audit.store import DbAudit
from kural.contracts.events import RunEvent
from kural.contracts.skill import Action, Locator, Risk, Skill, host_of
from kural.core.clock import SystemClock
from kural.core.config import get_settings
from kural.core.errors import KuralError
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.db.models import RepairQueue, Run, SkillRow
from kural.db.session import sessionmaker
from kural.executor.driver import PlaywrightDriver
from kural.executor.engine import EngineConfig, StepEngine
from kural.executor.politeness import site_slot
from kural.executor.runner import browser_page
from kural.guard.allowlist import read_allowlist
from kural.guard.tokens import RedisNonceStore, TokenKind
from kural.skills.edit import replace_locator
from kural.skills.loader import load_verified, parse_skill

log = logging.getLogger("kural.executor.probe")


class NullChannels:
    """A probe talks to nobody: no user events, no tokens, no secrets."""

    async def emit(self, ev: RunEvent) -> None:
        return None

    # Any: same signature as the Channels protocol (an opaque pending record).
    async def set_pending(self, run: str, step: str, record: dict[str, Any], ttl: int) -> None:
        return None

    async def clear_pending(self, run: str, step: str) -> None:
        return None

    async def wait_tokens(
        self, run: str, step: str, kinds: list[TokenKind], timeout_s: float
    ) -> dict[TokenKind, str] | None:
        return None

    async def wait_secret(self, run: str, step: str, timeout_s: float) -> str | None:
        return None

    async def cancelled(self, run: str) -> bool:
        return False


def read_only(skill: Skill) -> bool:
    # A CAPTCHA needs a person to answer it, so such a skill can't be re-checked
    # unattended: the probe never tries to get past one (it goes to manual check).
    return all(
        s.risk == Risk.READ and not s.secret and s.action != Action.CAPTCHA for s in skill.steps
    )


def with_locator(skill_yaml: str, step_id: str, new: Locator, version: int) -> Skill:
    return parse_skill(replace_locator(skill_yaml, step_id, new, version=version))


async def probe_repair(item_id: str) -> str:
    from kural.executor.tasks import _resolve_slots  # same slot resolution as real runs

    st = get_settings()
    sm = sessionmaker()
    audit = DbAudit(sm, st.audit_pepper.encode())
    cipher = FieldCipher(KeyRing.parse(st.field_encryption_keys, expected_len=32))
    ring = KeyRing.parse(st.skill_public_keys, expected_len=32)
    acl = read_allowlist(st.proxy_allowlist_path)

    async with sm() as s:
        item = await s.get(RepairQueue, uuid.UUID(item_id))
        if item is None or item.status != "proposed" or not item.new_locator:
            return "skipped"
        row = await s.get(SkillRow, (item.skill_id, item.skill_version))
        run = await s.get(Run, item.run_id) if item.run_id else None
        step_id, new_loc = item.step_id, Locator.model_validate(item.new_locator)

    async def finish(status: str, detail: dict[str, object]) -> str:
        async with sm() as s2, s2.begin():
            it = await s2.get(RepairQueue, uuid.UUID(item_id), with_for_update=True)
            if it is not None and it.status == "proposed":
                it.status = status
                it.evidence = {**(it.evidence or {}), "check": detail}
        await audit.append("executor", "repair.checked", {"item": item_id, "status": status})
        return status

    if row is None or run is None:
        return await finish("needs_manual_check", {"why": "run or skill version gone"})
    try:
        ls = load_verified(row.yaml, row.signature, ring, acl)
        candidate = with_locator(ls.yaml_text, step_id, new_loc, ls.skill.version)
    except (KuralError, ValueError) as e:
        return await finish("check_failed", {"why": type(e).__name__})
    if not read_only(candidate):
        return await finish("needs_manual_check", {"why": "skill is not read-only"})

    slots = await _resolve_slots(candidate, run, cipher)
    redis = Redis.from_url(st.redis_url)
    blocked: list[str] = []
    cfg = EngineConfig(
        user_id=str(run.user_id),
        run_id=f"probe-{item_id}",
        public_ring=KeyRing.parse(st.guard_public_keys, expected_len=32),
        nonces=RedisNonceStore(redis),
        clock=SystemClock(),
        confirm_timeout_s=1,
        secret_timeout_s=1,
        heartbeat_s=st.progress_heartbeat_s,
        step_delay_s=st.step_delay_ms / 1000,
    )
    started = datetime.now(UTC)
    try:
        host = host_of(next(x.url for x in candidate.steps if x.url))
        async with (
            site_slot(redis, host, st.site_lock_wait_s),
            browser_page(
                candidate,
                proxy_url=st.proxy_url,
                chromium_path=st.chromium_path,
                host_rules=st.browser_host_rules,
                blocked=blocked,
            ) as page,
        ):
            result = await StepEngine(
                candidate,
                candidate.version,
                slots,
                PlaywrightDriver(page),
                NullChannels(),
                # Probe steps aren't part of any user's run history (kept in memory
                # only); the outcome is audited once, as repair.checked.
                MemoryAudit(st.audit_pepper.encode()),
                cfg,
            ).run()
    except Exception as e:  # a crash is a failed check, never a pass
        log.warning("probe crashed: %s", type(e).__name__)
        return await finish("check_failed", {"why": type(e).__name__})
    finally:
        slots.clear()
        await redis.aclose()
    detail: dict[str, object] = {
        "outcome": result.outcome,
        "reason": (result.reason or "")[:100],
        "steps_passed": [a.step_id for a in result.actions],
        "seconds": round((datetime.now(UTC) - started).total_seconds(), 1),
    }
    return await finish("verified" if result.outcome == "succeeded" else "check_failed", detail)
