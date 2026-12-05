"""Slot resolution: run slots first, then the saved (encrypted) profile.

This is the only module that decrypts profile fields (enforced by import-linter), so
every decrypt path can be audited in one place.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.contracts.skill import Skill
from kural.core.errors import PolicyError
from kural.core.redaction import sensitive_values
from kural.crypto.fields import FieldCipher
from kural.db.models import Profile


async def profile_value(
    s: AsyncSession, cipher: FieldCipher, user_id: UUID, field: str
) -> str | None:
    prof = (
        await s.execute(
            select(Profile).where(Profile.user_id == user_id, Profile.field_name == field)
        )
    ).scalar_one_or_none()
    if prof is None:
        return None
    value = cipher.decrypt(field, prof.ciphertext)
    # Register so any accidental log line is masked (redaction is a backstop).
    sensitive_values.add(value)
    return value


async def resolve_slots(
    s: AsyncSession,
    cipher: FieldCipher,
    skill: Skill,
    user_id: UUID,
    run_slots: dict[str, str],
    names: Iterable[str] | None = None,
) -> dict[str, str]:
    """Resolve each needed slot; fail closed on missing or malformed values."""
    out: dict[str, str] = {}
    for name in names if names is not None else skill.slots:
        spec = skill.slots[name]
        value = run_slots.get(name)
        if value is None and spec.profile_field is not None:
            value = await profile_value(s, cipher, user_id, spec.profile_field)
        if value is None:
            raise PolicyError(f"slot missing: {name}")
        if not spec.accepts(value):
            # Never type a value that fails the skill's own validation.
            raise PolicyError(f"slot invalid: {name}")
        if spec.pii:
            sensitive_values.add(value)
        out[name] = value
    return out


async def rotate_profile_keys(
    s: AsyncSession, cipher: FieldCipher, *, batch: int = 500, dry_run: bool = False
) -> int:
    """Re-encrypt profile values not yet under the current key. Returns rows changed."""
    current = cipher.current_version
    changed = 0
    while True:
        rows = (
            (
                await s.execute(
                    select(Profile)
                    .where(Profile.key_version != current)
                    .order_by(Profile.id)
                    .limit(batch)
                    .offset(changed if dry_run else 0)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return changed
        for row in rows:
            if not dry_run:
                row.ciphertext = cipher.rotate(row.field_name, row.ciphertext)
                row.key_version = current
            changed += 1
        if not dry_run:
            await s.commit()
