"""Re-encrypt stored field ciphertexts under the newest FIELD_ENCRYPTION_KEYS version.

Rotation procedure (docs/security-controls.md):
  1. Add the new key as the highest version: FIELD_ENCRYPTION_KEYS="2:<new>,1:<old>".
  2. Restart API + worker (new writes use v2; v1 still decrypts).
  3. Run this script (use --dry-run first). It prints counts only, never values.
  4. When it reports 0 remaining, remove v1 from the ring.

Usage: python scripts/rotate_field_keys.py [--dry-run] [--batch 500]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts._env import load_env_files

load_env_files()

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from kural.audit.store import DbAudit  # noqa: E402
from kural.core.config import get_settings  # noqa: E402
from kural.crypto.fields import FieldCipher  # noqa: E402
from kural.crypto.keyring import KeyRing  # noqa: E402
from kural.db.models import Base, Guardian, ReceiptRow, Run  # noqa: E402
from kural.db.session import sessionmaker  # noqa: E402
from kural.profile.service import rotate_profile_keys  # noqa: E402

# (model, ciphertext column, field name used as HKDF info + AEAD associated data)
COLUMNS: list[tuple[type[Base], str, str]] = [
    (Run, "slots_ciphertext", "run_slots"),
    (ReceiptRow, "body_ciphertext", "receipt"),
    (Guardian, "contact_ciphertext", "guardian_contact"),
]


async def _rotate_column(
    s: AsyncSession, cipher: FieldCipher, model: type[Base], col: str, field: str, dry: bool
) -> int:
    current = f"v{cipher.current_version}."
    column = getattr(model, col)
    rows: Sequence[Base] = (
        (await s.execute(select(model).where(column.is_not(None), ~column.startswith(current))))
        .scalars()
        .all()
    )
    for row in rows:
        if not dry:
            setattr(row, col, cipher.rotate(field, getattr(row, col)))
    if not dry:
        await s.commit()
    return len(rows)


async def run(dry: bool, batch: int) -> dict[str, int]:
    st = get_settings()
    cipher = FieldCipher(KeyRing.parse(st.field_encryption_keys, expected_len=32))
    sm = sessionmaker()
    counts: dict[str, int] = {}
    async with sm() as s:
        counts["profiles"] = await rotate_profile_keys(s, cipher, batch=batch, dry_run=dry)
        for model, col, field in COLUMNS:
            counts[f"{model.__tablename__}.{col}"] = await _rotate_column(
                s, cipher, model, col, field, dry
            )
    if not dry:
        await DbAudit(sm, st.audit_pepper.encode()).append(
            "admin",
            "keys.field_rotated",
            {"to_version": cipher.current_version, **counts},
        )
    return counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--batch", type=int, default=500)
    a = ap.parse_args()
    counts = asyncio.run(run(a.dry_run, a.batch))
    verb = "would rotate" if a.dry_run else "rotated"
    for k, n in counts.items():
        print(f"{verb} {n:>6}  {k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
