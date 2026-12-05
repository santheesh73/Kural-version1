"""Seed dev data: dev user + consent + encrypted profile + admin + published signed skills."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts._env import load_env_files

load_env_files()

from sqlalchemy import select  # noqa: E402

from kural.audit.store import DbAudit  # noqa: E402
from kural.core.config import get_settings  # noqa: E402
from kural.core.redaction import last4  # noqa: E402
from kural.crypto.fields import FieldCipher  # noqa: E402
from kural.crypto.keyring import KeyRing  # noqa: E402
from kural.db.models import Consent, Profile, User  # noqa: E402
from kural.db.session import sessionmaker  # noqa: E402
from kural.guard.allowlist import read_allowlist  # noqa: E402
from kural.skills.loader import load_dir  # noqa: E402
from kural.skills.repository import publish  # noqa: E402

PRACTICE_SERVICE_NUMBER = "123456789012"  # fake number known to the practice site only


async def seed() -> None:
    st = get_settings()
    sm = sessionmaker()
    audit = DbAudit(sm, st.audit_pepper.encode())
    cipher = FieldCipher(KeyRing.parse(st.field_encryption_keys, expected_len=32))
    ring = KeyRing.parse(st.skill_public_keys, expected_len=32)
    skills = load_dir(Path(st.skills_dir), ring, read_allowlist(st.proxy_allowlist_path))
    async with sm() as s:
        for name, admin in (("dev", False), ("admin", True)):
            u = (
                await s.execute(select(User).where(User.display_name == name))
            ).scalar_one_or_none()
            if u is None:
                u = User(display_name=name, is_admin=admin)
                s.add(u)
                await s.flush()
                s.add(Consent(user_id=u.id, version="v1", channel="dev-seed"))
                if not admin:
                    s.add(
                        Profile(
                            user_id=u.id,
                            field_name="service_number",
                            ciphertext=cipher.encrypt("service_number", PRACTICE_SERVICE_NUMBER),
                            key_version=cipher.current_version,
                            last4=last4(PRACTICE_SERVICE_NUMBER),
                        )
                    )
        await s.commit()
    for ls in skills.values():
        async with sm() as s, s.begin():
            await publish(s, ls, audit)
    print(f"seeded users, profile, {len(skills)} skills; audit events: {await audit.verify()}")


if __name__ == "__main__":
    asyncio.run(seed())
