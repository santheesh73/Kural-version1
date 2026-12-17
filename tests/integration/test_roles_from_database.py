"""K-04: roles come from the database on every request; a token carries identity only.

The audit's finding: `admin_user` trusted the JWT `adm` claim, so an admin demoted or erased
in the database kept admin power for up to the 15-minute access-token lifetime, and anything
that could mint a token with `adm: true` was an admin.
"""

from __future__ import annotations

import time
from typing import Any

import jwt as pyjwt
import psycopg
import pytest

from kural.auth.jwt import decode, kid_of
from tests.integration.conftest import ENV

pytestmark = pytest.mark.integration


def _dsn() -> str:
    return ENV["DATABASE_URL"].replace("+asyncpg", "")


def _login(c: Any, name: str, *, admin: bool = False) -> tuple[dict[str, str], str]:
    r = c.post("/auth/dev-login", json={"display_name": name, "admin": admin}).json()
    return {"Authorization": f"Bearer {r['access_token']}"}, r["user_id"]


def _set(uid: str, **cols: Any) -> None:
    sets = ", ".join(f"{k} = %s" for k in cols)
    with psycopg.connect(_dsn(), autocommit=True) as c:
        c.execute(f"UPDATE users SET {sets} WHERE id = %s", (*cols.values(), uid))  # type: ignore[arg-type]


ADMIN_ONLY = "/admin/audit/verify"  # admin_user
ADMIN_LISTING = "/admin/skills"  # admin_user as well, a second route for the same rule


def test_a_token_carries_identity_not_roles(client: Any) -> None:
    h, _ = _login(client, "k04-claims", admin=True)
    claims = decode(ENV["JWT_SECRET"], h["Authorization"].split()[1])
    assert "adm" not in claims and "admin" not in claims and "roles" not in claims


def test_demoting_an_admin_takes_effect_on_the_next_request(client: Any) -> None:
    h, uid = _login(client, "k04-demoted", admin=True)
    assert client.get(ADMIN_ONLY, headers=h).status_code == 200
    _set(uid, is_admin=False)
    assert client.get(ADMIN_ONLY, headers=h).status_code == 403
    assert client.get(ADMIN_LISTING, headers=h).status_code == 403


def test_promoting_a_user_takes_effect_without_a_new_token(client: Any) -> None:
    h, uid = _login(client, "k04-promoted")
    assert client.get(ADMIN_ONLY, headers=h).status_code == 403
    _set(uid, is_admin=True)
    assert client.get(ADMIN_ONLY, headers=h).status_code == 200


def test_an_erased_admin_has_no_admin_access(client: Any) -> None:
    h, uid = _login(client, "k04-erased", admin=True)
    assert client.get(ADMIN_ONLY, headers=h).status_code == 200
    _set(uid, deleted_at="2026-01-01T00:00:00Z")
    assert client.get(ADMIN_ONLY, headers=h).status_code == 403
    _set(uid, deleted_at=None)  # leave the shared test database as it was


def test_an_admin_claim_in_a_validly_signed_token_grants_nothing(client: Any) -> None:
    """Even a token signed with the real secret that SAYS adm: true (e.g. one minted by a
    process that should not have been able to) is not an admin if the database says no."""
    _, uid = _login(client, "k04-claimed")
    now = int(time.time())
    tok = pyjwt.encode(
        {
            "sub": uid,
            "adm": True,
            "roles": ["admin", "maintainer"],
            "iat": now,
            "exp": now + 600,
            "aud": "kural",
            "iss": "kural-api",
            "typ": "access",
        },
        ENV["JWT_SECRET"],
        algorithm="HS256",
        headers={"kid": kid_of(ENV["JWT_SECRET"])},
    )
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get(ADMIN_ONLY, headers=h).status_code == 403
    assert "admin" not in client.get("/forge/me", headers=h).json()["roles"]


def test_forge_roles_follow_the_database_too(client: Any) -> None:
    h, uid = _login(client, "k04-forge", admin=True)
    assert "admin" in client.get("/forge/me", headers=h).json()["roles"]
    _set(uid, is_admin=False)
    assert "admin" not in client.get("/forge/me", headers=h).json()["roles"]


def test_no_code_path_reads_a_role_from_the_token() -> None:
    """The claim name must not appear anywhere a token is read or written."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "kural"
    for f in root.rglob("*.py"):
        text = f.read_text()
        assert '"adm"' not in text and "'adm'" not in text, f
