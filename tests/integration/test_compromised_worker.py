"""K-01: a compromised executor worker still cannot mint sessions or tokens, call
user-only endpoints, or reach the data that makes a user.

"Compromised" is modelled the strong way: the attacker has EVERYTHING the running worker
process has: its real environment and its real database login (the least-privilege role,
kural/db/roles.py). Nothing here is mocked.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import jwt as pyjwt
import psycopg
import pytest
from psycopg import errors

from kural.auth.jwt import kid_of
from kural.core.safety import EXECUTOR_FORBIDDEN
from tests.integration.conftest import ENV, WORK

pytestmark = pytest.mark.integration

PROCESSES = ("worker", "sandbox", "maintenance")


def _dsn(env: dict[str, str]) -> str:
    u = urlsplit(env["DATABASE_URL"].replace("+asyncpg", ""))
    return f"postgresql://{u.username}:{u.password}@{u.hostname}:{u.port}{u.path}"


@pytest.mark.parametrize("name", PROCESSES)
def test_the_process_environment_holds_none_of_the_apis_secrets(
    stack: dict[str, Any], name: str
) -> None:
    env = stack["proc_envs"][name]
    held = [n for n in EXECUTOR_FORBIDDEN if env.get(n.upper())]
    assert held == []
    # ...and no other process's database login either.
    assert ENV["DATABASE_URL"] != env["DATABASE_URL"]
    for other in ("API", "WORKER", "SANDBOX", "MAINT"):
        if other != {"worker": "WORKER", "sandbox": "SANDBOX", "maintenance": "MAINT"}[name]:
            assert env.get(f"{other}_DB_PASSWORD") is None


def _forged_tokens(stack: dict[str, Any], user_id: str) -> list[str]:
    """Every way a worker-side attacker could try to sign a session: with each secret the
    worker actually has, an empty key, and (kid is not secret) the API's real key id."""
    env = stack["proc_envs"]["worker"]
    candidates = ["", *[v for k, v in env.items() if k.endswith(("PEPPER", "_PASSWORD"))]]
    candidates += [env["DATABASE_URL"], env["FIELD_ENCRYPTION_KEYS"]]
    out = []
    real_kid = kid_of(ENV["JWT_SECRET"])
    for secret in candidates:
        for kid in (kid_of(secret or "x"), real_kid):
            out.append(
                pyjwt.encode(
                    {
                        "sub": user_id,
                        "adm": True,
                        "iss": "kural-api",
                        "aud": "kural",
                        "exp": 4102444800,
                        "iat": 1,
                    },
                    secret or "x",  # PyJWT refuses an empty HMAC key outright
                    algorithm="HS256",
                    headers={"kid": kid},
                )
            )
    out.append(pyjwt.encode({"sub": user_id, "adm": True}, key=None, algorithm="none"))
    return out


def test_forged_sessions_are_rejected_by_every_user_only_endpoint(
    client: Any, stack: dict[str, Any], auth: dict[str, str]
) -> None:
    me = client.get("/me", headers=auth)
    assert me.status_code == 200, me.text
    uid = me.json()["id"]
    for tok in _forged_tokens(stack, uid):
        h = {"Authorization": f"Bearer {tok}"}
        for method, path in (
            ("GET", "/me"),
            ("GET", "/receipts"),
            ("POST", "/runs"),
            ("GET", "/admin/skills"),
            ("GET", "/admin/audit/verify"),
        ):
            r = client.request(method, path, headers=h, json={} if method != "GET" else None)
            assert r.status_code in (401, 403), (method, path, r.status_code)


@pytest.mark.parametrize("name", PROCESSES)
def test_the_guard_key_is_not_there_to_mint_a_confirmation_token(
    stack: dict[str, Any], name: str
) -> None:
    """Run the real thing: a fresh interpreter with the process's exact environment tries
    to build the Guard's minter from its own settings."""
    code = (
        "from kural.core.config import get_settings;"
        "from kural.crypto.keyring import KeyRing;"
        "s = get_settings();"
        "assert not s.guard_signing_keys, 'GUARD_SIGNING_KEYS present';"
        "assert not s.jwt_secret and not s.skill_signing_key;"
        "KeyRing.parse(s.guard_signing_keys)"
    )
    env = stack["proc_envs"][name]
    r = subprocess.run(
        [sys.executable, "-c", code],
        cwd=WORK,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode != 0
    assert "present" not in r.stderr, r.stderr  # it failed because there was no key to use
    assert "ValueError" in r.stderr or "KeyError" in r.stderr or "Error" in r.stderr


# What an attacker with the worker's database login tries, per process. Each statement
# must be refused by Postgres itself ("permission denied"), not by application code.
HARMFUL = [
    # become a user / keep a session alive
    "INSERT INTO sessions DEFAULT VALUES",
    "UPDATE sessions SET revoked_at = NULL",
    "SELECT refresh_hash FROM sessions",
    "SELECT * FROM webauthn_credentials",
    "INSERT INTO consents DEFAULT VALUES",
    "UPDATE guardians SET status = 'active'",
    "INSERT INTO guardian_requests DEFAULT VALUES",
    "SELECT * FROM phone_pins",
    "SELECT * FROM safe_words",
    # promote yourself in the Forge
    "INSERT INTO forge_roles DEFAULT VALUES",
    "UPDATE forge_roles SET role = 'maintainer'",
    # rewrite history or turn off the tamper evidence
    "UPDATE audit_log SET detail = '{}'",
    "DELETE FROM audit_log",
    "TRUNCATE audit_log",
    "ALTER TABLE audit_log DISABLE TRIGGER ALL",
    "DROP TRIGGER audit_log_no_update_delete ON audit_log",
    "DROP TRIGGER audit_log_no_truncate ON audit_log",
    # publish or change a skill
    "UPDATE skills SET status = 'published'",
    "INSERT INTO skills DEFAULT VALUES",
    "DELETE FROM skills",
]


# The maintenance role anonymises accounts in place, so it needs the users table; the
# browser worker and the Forge sandbox must not even read it.
NOT_FOR_BROWSER_WORKERS = ["UPDATE users SET deleted_at = NULL", "SELECT * FROM users"]


@pytest.mark.parametrize("name", PROCESSES)
def test_the_database_login_is_refused_everything_that_makes_or_hides_a_user(
    stack: dict[str, Any], name: str
) -> None:
    refused = 0
    with psycopg.connect(_dsn(stack["proc_envs"][name]), autocommit=True) as c:
        for stmt in HARMFUL + (NOT_FOR_BROWSER_WORKERS if name != "maintenance" else []):
            try:
                c.execute(stmt)  # type: ignore[arg-type]
            except (errors.InsufficientPrivilege, errors.UndefinedTable):
                refused += 1
            except errors.Error as e:  # a constraint error means Postgres ALLOWED it
                pytest.fail(f"{name}: allowed ({type(e).__name__}): {stmt}")
            else:
                pytest.fail(f"{name}: executed: {stmt}")
    assert refused >= len(HARMFUL)


@pytest.mark.parametrize("name", PROCESSES)
def test_the_database_login_is_not_a_superuser_or_owner(stack: dict[str, Any], name: str) -> None:
    with psycopg.connect(_dsn(stack["proc_envs"][name]), autocommit=True) as c:
        role, sup, create_role, bypass, owner_of = c.execute(
            """SELECT current_user, rolsuper, rolcreaterole, rolbypassrls,
                      (SELECT count(*) FROM pg_tables WHERE tableowner = current_user)
               FROM pg_roles WHERE rolname = current_user"""
        ).fetchone()  # type: ignore[misc]
    assert role.startswith("kural_") and role != "kural"
    assert (sup, create_role, bypass, owner_of) == (False, False, False, 0)


def test_the_maintenance_login_can_clear_but_never_set_the_admin_flag(
    stack: dict[str, Any],
) -> None:
    """Erasure must be able to un-admin an erased account; it must not be able to promote."""
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", ""), autocommit=True) as owner:
        uid = owner.execute(
            "INSERT INTO users (id, display_name, lang, is_admin) "
            "VALUES (gen_random_uuid(), 'k01-victim', 'ta', false) RETURNING id"
        ).fetchone()[0]  # type: ignore[index]
    try:
        with (
            psycopg.connect(_dsn(stack["proc_envs"]["maintenance"]), autocommit=True) as c,
            pytest.raises(errors.InsufficientPrivilege),
        ):
            c.execute("UPDATE users SET is_admin = true WHERE id = %s", (uid,))
        with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", ""), autocommit=True) as o:
            o.execute("UPDATE users SET is_admin = true WHERE id = %s", (uid,))  # owner may
        with psycopg.connect(_dsn(stack["proc_envs"]["maintenance"]), autocommit=True) as c:
            c.execute("UPDATE users SET is_admin = false WHERE id = %s", (uid,))
    finally:
        with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", ""), autocommit=True) as o:
            o.execute("DELETE FROM users WHERE id = %s", (uid,))


def test_the_running_parser_process_holds_no_secret_and_no_database_login(
    stack: dict[str, Any],
) -> None:
    """K-02, on the real stack: the parser the API talks to was started with an empty
    environment (as in compose), and /proc says so."""
    import subprocess as sp

    pid = sp.run(
        ["pgrep", "-f", "kural.documents.parser_app:create_app"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()[0]
    environ = Path(f"/proc/{pid}/environ").read_bytes().decode()
    from kural.core.safety import PARSER_FORBIDDEN_ENV

    held = [n for n in PARSER_FORBIDDEN_ENV if f"{n}=" in environ]
    assert held == [], held
    assert ENV["JWT_SECRET"] not in environ and ENV["GUARD_SIGNING_KEYS"] not in environ
