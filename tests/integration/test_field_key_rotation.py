"""scripts/rotate_field_keys.py re-encrypts every ciphertext under the newest key."""

from __future__ import annotations

import asyncio
import base64
import os
from typing import Any

import pytest

pytestmark = pytest.mark.integration


def test_rotation_moves_everything_to_new_key(stack: Any, client: Any, auth: Any) -> None:
    from sqlalchemy import select, text

    from kural.core.config import get_settings
    from kural.crypto.fields import FieldCipher
    from kural.crypto.keyring import KeyRing
    from kural.db.models import Profile, ReceiptRow, Run
    from kural.db.session import sessionmaker
    from scripts import rotate_field_keys

    old_spec = os.environ["FIELD_ENCRYPTION_KEYS"]
    new_key = base64.b64encode(os.urandom(32)).decode()

    async def snapshot() -> list[tuple[str, str, str, Any]]:
        out = []
        async with sessionmaker()() as s:
            for tbl, col in (
                ("profiles", "ciphertext"),
                ("runs", "slots_ciphertext"),
                ("receipts", "body_ciphertext"),
            ):
                for rid, val in (await s.execute(text(f"SELECT id, {col} FROM {tbl}"))).all():
                    out.append((tbl, col, str(rid), val))
        return out

    async def restore(rows: list[tuple[str, str, str, Any]]) -> None:
        # Put the original v1 ciphertexts back so the worker (old key only) keeps working.
        async with sessionmaker()() as s, s.begin():
            for tbl, col, rid, val in rows:
                await s.execute(
                    text(f"UPDATE {tbl} SET {col} = :v WHERE id = :i"), {"v": val, "i": rid}
                )
            await s.execute(text("UPDATE profiles SET key_version = 1"))

    before = asyncio.run(snapshot())
    assert any(t == "profiles" for t, *_ in before)
    os.environ["FIELD_ENCRYPTION_KEYS"] = f"{old_spec},2:{new_key}"
    get_settings.cache_clear()
    try:
        dry = asyncio.run(rotate_field_keys.run(dry=True, batch=2))
        assert dry["profiles"] >= 1
        counts = asyncio.run(rotate_field_keys.run(dry=False, batch=2))
        assert counts["profiles"] == dry["profiles"]
        again = asyncio.run(rotate_field_keys.run(dry=True, batch=2))
        assert all(n == 0 for n in again.values()), again

        cipher = FieldCipher(KeyRing.parse(os.environ["FIELD_ENCRYPTION_KEYS"], expected_len=32))

        async def check() -> None:
            async with sessionmaker()() as s:
                for p in (await s.execute(select(Profile))).scalars():
                    assert p.ciphertext.startswith("v2.") and p.key_version == 2
                    cipher.decrypt(p.field_name, p.ciphertext)
                for r in (
                    await s.execute(select(Run).where(Run.slots_ciphertext.is_not(None)))
                ).scalars():
                    assert r.slots_ciphertext and r.slots_ciphertext.startswith("v2.")
                    cipher.decrypt("run_slots", r.slots_ciphertext)
                for rc in (await s.execute(select(ReceiptRow))).scalars():
                    cipher.decrypt("receipt", rc.body_ciphertext)

        asyncio.run(check())
    finally:
        os.environ["FIELD_ENCRYPTION_KEYS"] = old_spec
        get_settings.cache_clear()
        asyncio.run(restore(before))
