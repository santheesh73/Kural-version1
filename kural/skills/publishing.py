"""Two-person skill publishing, signed server-side.

Lifecycle: ``review`` (a draft from Skill Forge, a repair or an upload; unsigned) →
``published`` (signed here, by a *different* admin) or ``rejected``. Retiring stays a
one-person kill switch (admin router).

Why each rule:
- Drafts are schema-validated on the way in and again before signing: nothing invalid is
  ever signed.
- The reviewer must differ from the author, so one compromised or careless admin can't
  ship a workflow alone. The solo-dev override exists only in dev/test and is audited as
  a warning on every use.
- Signing happens only here, in the API process (the worker/beat containers get an empty
  ``SKILL_SIGNING_KEY``), and the signed text is re-verified with the *public* ring before
  it is stored, exactly as the executor will load it.
- A skill whose hosts are not in the egress ACL is refused: the proxy would block it
  anyway, and publishing must not imply new network reach. Regenerate the ACL
  (``make gen-acl`` / ``scripts/gen_proxy_acl.py --from-db``), reload the proxy, retry.
"""

from __future__ import annotations

import difflib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.chain import AuditSink
from kural.core.errors import KuralError
from kural.crypto.keyring import KeyRing
from kural.crypto.signing import sign_skill
from kural.db.models import SkillRow
from kural.guard.allowlist import missing_from_acl
from kural.skills.loader import load_verified, parse_skill

MAX_YAML = 64 * 1024


class PublishError(KuralError):
    """A publishing rule refused the change (message is safe to show an admin)."""


@dataclass(frozen=True)
class Draft:
    id: str
    version: int


async def latest_version(s: AsyncSession, skill_id: str) -> int:
    v = await s.scalar(select(func.max(SkillRow.version)).where(SkillRow.id == skill_id))
    return int(v or 0)


async def create_draft(
    s: AsyncSession, yaml_text: str, author_id: uuid.UUID, audit: AuditSink, *, origin: str
) -> Draft:
    if len(yaml_text.encode()) > MAX_YAML:
        raise PublishError("skill is too large")
    skill = parse_skill(yaml_text)  # schema + every skill rule
    latest = await latest_version(s, skill.id)
    if skill.version != latest + 1:
        raise PublishError(f"version must be {latest + 1}")
    s.add(
        SkillRow(
            id=skill.id,
            version=skill.version,
            yaml=yaml_text,
            signature="",
            status="review",
            author_id=author_id,
        )
    )
    await s.flush()
    await audit.append(
        "admin",
        "skill.draft_created",
        {"skill_id": skill.id, "version": skill.version, "origin": origin},
    )
    return Draft(skill.id, skill.version)


async def previous_yaml(s: AsyncSession, skill_id: str, version: int) -> str:
    row = (
        await s.execute(
            select(SkillRow)
            .where(SkillRow.id == skill_id, SkillRow.version < version)
            .order_by(SkillRow.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row.yaml if row else ""


def diff(old: str, new: str, old_name: str, new_name: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=old_name,
            tofile=new_name,
        )
    )


def hosts_missing(yaml_text: str, acl: set[str]) -> list[str]:
    return sorted(missing_from_acl(parse_skill(yaml_text), acl))


async def approve(
    s: AsyncSession,
    skill_id: str,
    version: int,
    reviewer_id: uuid.UUID,
    *,
    signing_ring: KeyRing | None,
    public_ring: KeyRing,
    acl: set[str],
    allow_solo: bool,
    audit: AuditSink,
) -> None:
    row = await s.get(SkillRow, (skill_id, version), with_for_update=True)
    if row is None or row.status != "review":
        raise PublishError("not awaiting review")
    if row.author_id == reviewer_id:
        if not allow_solo:
            raise PublishError("a different admin must review this skill")
        await audit.append(
            "admin",
            "skill.solo_review",
            {"skill_id": skill_id, "version": version, "warning": "author reviewed own skill"},
        )
    if "TODO:" in row.yaml:
        # Forge drafts mark what only a human can write (Tamil text, ToS review, ...).
        raise PublishError("resolve every TODO before publishing")
    missing = hosts_missing(row.yaml, acl)
    if missing:
        raise PublishError(f"hosts not in egress ACL: {missing}; regenerate it and reload proxy")
    if signing_ring is None:
        raise PublishError("server has no skill signing key")
    signature = sign_skill(row.yaml, signing_ring)
    # Load it exactly as the executor will (public ring + ACL) before it goes live.
    load_verified(row.yaml, signature, public_ring, acl)
    row.signature = signature
    row.status = "published"
    row.reviewer_id = reviewer_id
    row.published_at = datetime.now(UTC)
    await s.flush()
    await audit.append(
        "admin",
        "skill.published",
        {"skill_id": skill_id, "version": version, "reviewer": str(reviewer_id)},
    )


async def reject(
    s: AsyncSession, skill_id: str, version: int, reviewer_id: uuid.UUID, audit: AuditSink
) -> None:
    row = await s.get(SkillRow, (skill_id, version), with_for_update=True)
    if row is None or row.status != "review":
        raise PublishError("not awaiting review")
    row.status, row.reviewer_id = "rejected", reviewer_id
    await s.flush()
    await audit.append("admin", "skill.rejected", {"skill_id": skill_id, "version": version})
