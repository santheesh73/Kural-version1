"""Guard service (API process): independent read-back + values_hash for a pending step."""

from __future__ import annotations

import hmac
import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.contracts.skill import Risk, Skill
from kural.core.errors import PolicyError
from kural.db.models import Run
from kural.guard.allowlist import read_allowlist
from kural.guard.binding import binding, bound_slots
from kural.guard.readback import helper_summary
from kural.guard.values import TokenScope, token_scope
from kural.profile.service import resolve_slots
from kural.skills.repository import latest_published


async def _resolve(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> tuple[Skill, dict[str, str]]:
    assert run.skill_id is not None
    ls = await latest_published(
        s, run.skill_id, st.skill_ring, read_allowlist(st.settings.proxy_allowlist_path)
    )
    skill = ls.skill
    if skill.version != rec.get("skill_version") or skill.id != rec.get("skill_id"):
        raise PolicyError("pending step does not match the published skill")
    if skill.step(step_id).risk == Risk.READ:
        raise PolicyError("step does not need confirmation")
    user_slots: dict[str, str] = (
        json.loads(st.cipher.decrypt("run_slots", run.slots_ciphertext))
        if run.slots_ciphertext
        else {}
    )
    values = await resolve_slots(
        s, st.cipher, skill, run.user_id, user_slots, bound_slots(skill, step_id)
    )
    return skill, values


async def guard_binding(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> tuple[str, Bilingual]:
    """Resolve values ourselves (encrypted run slots + encrypted profile) and derive the
    hash + read-back from the verified skill. The executor's record is only used to
    check the skill version and to compare hashes."""
    skill, values = await _resolve(st, s, run, step_id, rec)
    return binding(skill, step_id, values)


async def guard_helper_view(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> tuple[str, Bilingual]:
    """Hash + the helper's summary (skill title + masked values), from the same
    Guard-resolved values the user heard."""
    skill, values = await _resolve(st, s, run, step_id, rec)
    vh, _ = binding(skill, step_id, values)
    return vh, helper_summary(skill, values)


async def guard_scope(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> TokenScope:
    """The token's scope, from the published skill (never the executor's record)."""
    skill, _ = await _resolve(st, s, run, step_id, rec)
    return token_scope(skill, step_id)


def hashes_match(guard_hash: str, executor_hash: object) -> bool:
    return isinstance(executor_hash, str) and hmac.compare_digest(guard_hash, executor_hash)
