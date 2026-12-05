"""Guard service (API process): independent read-back + values_hash for a pending step."""

from __future__ import annotations

import hmac
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.contracts.skill import Risk
from kural.core.errors import PolicyError
from kural.db.models import Profile, Run
from kural.guard.allowlist import read_allowlist
from kural.guard.binding import binding, bound_slots
from kural.skills.repository import latest_published


async def guard_binding(
    st: AppState, s: AsyncSession, run: Run, step_id: str, rec: dict[str, Any]
) -> tuple[str, Bilingual]:
    """Resolve values ourselves (encrypted run slots + encrypted profile) and derive the
    hash + read-back from the verified skill. The executor's record is only used to
    check the skill version and to compare hashes."""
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
    values: dict[str, str] = {}
    for name in bound_slots(skill, step_id):
        if skill.slots[name].source == "profile":
            prof = (
                await s.execute(
                    select(Profile).where(
                        Profile.user_id == run.user_id, Profile.field_name == name
                    )
                )
            ).scalar_one_or_none()
            if prof is None:
                raise PolicyError("profile field missing")
            values[name] = st.cipher.decrypt(name, prof.ciphertext)
        else:
            values[name] = user_slots[name]
    return binding(skill, step_id, values)


def hashes_match(guard_hash: str, executor_hash: object) -> bool:
    return isinstance(executor_hash, str) and hmac.compare_digest(guard_hash, executor_hash)
