"""DB access for skills (publish/load) — always re-verifies on load."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.chain import AuditSink
from kural.crypto.keyring import KeyRing
from kural.db.models import SkillRow
from kural.guard.policy import check_skill_runnable
from kural.skills.loader import LoadedSkill, load_verified


async def publish(s: AsyncSession, ls: LoadedSkill, audit: AuditSink) -> None:
    row = await s.get(SkillRow, (ls.skill.id, ls.skill.version))
    if row is None:
        row = SkillRow(id=ls.skill.id, version=ls.skill.version)
        s.add(row)
    row.yaml = ls.yaml_text
    row.signature = ls.signature
    row.status = "published"
    row.published_at = datetime.now(UTC)
    await s.flush()
    await audit.append(
        "admin", "skill.published", {"skill_id": ls.skill.id, "version": ls.skill.version}
    )


async def latest_published(
    s: AsyncSession, skill_id: str, ring: KeyRing, acl: set[str] | None
) -> LoadedSkill:
    row = (
        await s.execute(
            select(SkillRow)
            .where(SkillRow.id == skill_id, SkillRow.status == "published")
            .order_by(SkillRow.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        check_skill_runnable("missing", False)
    assert row is not None
    ls = load_verified(row.yaml, row.signature, ring, acl)
    check_skill_runnable(row.status, True)
    return ls


async def all_published(s: AsyncSession, ring: KeyRing, acl: set[str] | None) -> list[LoadedSkill]:
    rows = (await s.execute(select(SkillRow).where(SkillRow.status == "published"))).scalars().all()
    return [load_verified(r.yaml, r.signature, ring, acl) for r in rows]
