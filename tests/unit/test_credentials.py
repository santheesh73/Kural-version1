"""K-09: Postgres and Redis are reached with generated passwords, in every environment.

The audit found Redis running without a password (it holds the 30-second secrets, the
confirmation tokens and the replay nonces), Postgres on ``kural:kural`` and the API port
published on every interface. Nothing here has a default password to fall back on.
"""

from __future__ import annotations

import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from kural.core.config import Settings
from kural.core.safety import (
    PARSER_FORBIDDEN_ENV,
    UnsafeConfigurationError,
    credential_problems,
    enforce_component_secrets,
)
from kural.core.urls import password_of, weakness, with_password
from scripts.gen_keys import SERVICE_ENV, generate, process_env_files, read_env

ROOT = Path(__file__).resolve().parents[2]
COMPOSE: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SVC = COMPOSE["services"]

# Made fresh each run: a test credential should never be a literal that looks like a real one.
STRONG_DB = f"postgresql+asyncpg://kural:{secrets.token_hex(12)}@db:5432/kural"
STRONG_REDIS = f"redis://:{secrets.token_hex(12)}@redis:6379/0"
KEYS = {
    "jwt_secret": "j" * 40,
    "audit_pepper": "p" * 24,
    "field_encryption_keys": "k1:" + "A" * 43,
    "guard_public_keys": "g1:" + "B" * 43,
    "skill_public_keys": "s1:" + "C" * 43,
}


def s(**kw: Any) -> Settings:
    return Settings(_env_file=None, kural_env=kw.pop("kural_env", "dev"), **kw)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _no_ambient_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    # A full `pytest` run imports the integration conftest, which exports its own URLs.
    for name in ("PGPASSWORD", "REDIS_PASSWORD", "DATABASE_URL", "REDIS_URL"):
        monkeypatch.delenv(name, raising=False)


# --- the helpers -----------------------------------------------------------------------


def test_with_password_only_fills_a_missing_password() -> None:
    assert with_password("redis://redis:6379/0", "abc123") == "redis://:abc123@redis:6379/0"
    assert with_password(STRONG_REDIS, "other") == STRONG_REDIS
    assert with_password("redis://redis:6379/0", "") == "redis://redis:6379/0"


def test_special_characters_in_a_password_are_escaped() -> None:
    url = with_password("redis://h:6379/0", "a/b@c:d")
    assert password_of(url) == "a%2Fb%40c%3Ad"  # the client library unquotes it again


@pytest.mark.parametrize(
    "pw", ["", "kural", "postgres", "password", "REDIS", "short-one", "x" * 11]
)
def test_weak_and_default_passwords_are_refused(pw: str) -> None:
    assert weakness(pw)


def test_a_generated_password_is_accepted() -> None:
    assert weakness(generate()["REDIS_PASSWORD"]) is None
    assert weakness(generate()["POSTGRES_PASSWORD"]) is None


# --- Settings and the start-up refusal ---------------------------------------------------


def test_settings_carry_no_default_credentials() -> None:
    d = s()
    assert password_of(d.database_url) == "" and password_of(d.redis_url) == ""


def test_the_redis_password_joins_the_url() -> None:
    assert password_of(s(redis_password="r" * 20).redis_url) == "r" * 20


@pytest.mark.parametrize("env", ["dev", "test", "prod"])
def test_default_credentials_are_refused_in_every_environment(env: str) -> None:
    bad = s(kural_env=env, database_url="postgresql+asyncpg://kural:kural@db/kural")
    problems = credential_problems(bad, "worker")
    assert any("database password is a well-known default" in p for p in problems)
    assert any("REDIS_PASSWORD" in p for p in problems)
    with pytest.raises(UnsafeConfigurationError, match="credentials"):
        enforce_component_secrets(
            s(kural_env=env, **KEYS, database_url=STRONG_DB),  # Redis still has none
            "api",
        )


def test_real_credentials_start_every_component() -> None:
    ok = s(**KEYS, database_url=STRONG_DB, redis_url=STRONG_REDIS)
    for component in ("api", "worker", "sandbox", "maintenance"):
        assert credential_problems(ok, component) == []


def test_an_executor_role_may_use_pgpassword_instead_of_a_url_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The K-01 pattern: the URL names the role, PGPASSWORD (its own env file) is the secret.
    url = "postgresql+asyncpg://kural_worker@postgres:5432/kural"
    cfg = s(database_url=url, redis_url=STRONG_REDIS)
    assert any("database password" in p for p in credential_problems(cfg, "worker", {}))
    assert credential_problems(cfg, "worker", {"PGPASSWORD": secrets.token_hex(12)}) == []
    assert any(
        "well-known" in p for p in credential_problems(cfg, "worker", {"PGPASSWORD": "kural"})
    )


def test_the_scheduler_needs_redis_alone() -> None:
    assert credential_problems(s(redis_url=STRONG_REDIS), "beat", {}) == []


def test_the_parser_must_not_hold_the_redis_password() -> None:
    assert "REDIS_PASSWORD" in PARSER_FORBIDDEN_ENV


# --- key generation ------------------------------------------------------------------------


def test_generated_passwords_are_distinct_and_strong() -> None:
    k = generate()
    names = ("POSTGRES_PASSWORD", "API_DB_PASSWORD", "REDIS_PASSWORD", "WORKER_DB_PASSWORD")
    pws = {k[n] for n in names}
    assert len(pws) == len(names) and all(weakness(p) is None for p in pws)
    # The API's own login is NOT the schema owner's (K-07): its URL and PGPASSWORD carry the
    # `kural_api` role's password, and the owner's stays out of the API's file.
    assert k["PGPASSWORD"] == k["API_DB_PASSWORD"] != k["POSTGRES_PASSWORD"]
    assert password_of(k["DATABASE_URL"]) == k["API_DB_PASSWORD"]
    assert "kural_api:" in k["DATABASE_URL"]


def test_the_owner_password_is_written_only_to_its_own_file() -> None:
    keys = generate()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / ".env.local"
        subprocess.run(
            [sys.executable, str(ROOT / "scripts/gen_keys.py"), "--out", str(out)],
            check=True,
            capture_output=True,
            cwd=ROOT,
        )
        assert "POSTGRES_PASSWORD" not in read_env(out)
        assert read_env(Path(tmp) / ".env.postgres").keys() == {"POSTGRES_PASSWORD"}
    assert "POSTGRES_PASSWORD" in keys  # generated, but only for the database container


def test_add_missing_moves_an_old_owner_password_out_of_the_api_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / ".env.local"
        old = generate()
        out.write_text(
            "".join(
                f"{n}={old[n]}\n"
                for n in ("POSTGRES_PASSWORD", "PGPASSWORD", "DATABASE_URL", "REDIS_PASSWORD")
            )
        )
        subprocess.run(
            [sys.executable, str(ROOT / "scripts/gen_keys.py"), "--out", str(out), "--add-missing"],
            check=True,
            capture_output=True,
            cwd=ROOT,
        )
        env = read_env(out)
        assert "POSTGRES_PASSWORD" not in env
        assert (
            read_env(Path(tmp) / ".env.postgres")["POSTGRES_PASSWORD"] == old["POSTGRES_PASSWORD"]
        )
        assert env["PGPASSWORD"] == env["API_DB_PASSWORD"]
        assert "kural_api:" in env["DATABASE_URL"]


def test_service_env_files_hold_exactly_one_password_each() -> None:
    keys = generate()
    with tempfile.TemporaryDirectory() as tmp:
        process_env_files(keys, Path(tmp))
        for name, names in SERVICE_ENV.items():
            assert set(read_env(Path(tmp) / name)) == set(names)
        for name in (".env.worker", ".env.sandbox", ".env.maint"):
            env = read_env(Path(tmp) / name)
            assert env["REDIS_PASSWORD"] == keys["REDIS_PASSWORD"]
            assert "POSTGRES_PASSWORD" not in env and "JWT_SECRET" not in env


# --- the compose file (the audit's A08 and published-port findings) ----------------------


def test_redis_requires_a_password() -> None:
    cmd = " ".join(SVC["redis"]["command"])
    assert "--requirepass" in cmd and "REDIS_PASSWORD" in cmd
    assert ".env.redis" in SVC["redis"]["env_file"]
    assert "REDISCLI_AUTH" in str(SVC["redis"]["healthcheck"])  # or the health check fails


def test_postgres_has_a_generated_password_and_scram() -> None:
    pg = SVC["postgres"]
    assert ".env.postgres" in pg["env_file"]
    assert "POSTGRES_PASSWORD" not in pg["environment"]
    assert "scram-sha-256" in pg["environment"]["POSTGRES_INITDB_ARGS"]


def test_no_service_has_a_default_password_in_the_compose_file() -> None:
    text = (ROOT / "docker-compose.yml").read_text()
    assert "kural:kural@" not in text and "POSTGRES_PASSWORD: kural" not in text


def test_every_redis_client_is_given_the_password() -> None:
    for name, svc in SVC.items():
        env = svc.get("environment") or {}
        if "REDIS_URL" not in env:
            continue
        files = svc.get("env_file") or []
        holders = [
            f
            for f in files
            if f in (".env.local", ".env.worker", ".env.sandbox", ".env.maint", ".env.redis")
        ]
        assert holders, f"{name} reaches Redis but has no env file with REDIS_PASSWORD"


def test_only_the_api_port_is_published_and_only_on_loopback() -> None:
    assert SVC["api"]["ports"] == ["127.0.0.1:8000:8000"]
    for name in ("postgres", "redis", "worker", "forge-sandbox", "maintenance", "doc-parser"):
        assert "ports" not in SVC[name]
