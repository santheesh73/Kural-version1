"""K-01: every process holds only the secrets it needs, and refuses to start otherwise."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import tempfile

import pytest

from kural.core.config import Settings
from kural.core.safety import (
    EXECUTOR_FORBIDDEN,
    UnsafeConfigurationError,
    enforce_component_secrets,
    forbidden_secrets_held,
    missing_required,
)

WORKER_OK = {
    "audit_pepper": "p" * 24,
    "field_encryption_keys": "k1:" + "A" * 43,
    "guard_public_keys": "g1:" + "B" * 43,
    "skill_public_keys": "s1:" + "C" * 43,
}
GOOD_API = {
    "jwt_secret": "j" * 40,
    "audit_pepper": "p" * 24,
    "field_encryption_keys": "k1:" + "A" * 43,
    "guard_public_keys": "g1:" + "B" * 43,
    "skill_public_keys": "s1:" + "C" * 43,
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Other tests export these into os.environ; each case here names exactly what it holds."""
    for name in (*EXECUTOR_FORBIDDEN, *GOOD_API, "kural_component"):
        monkeypatch.delenv(name.upper(), raising=False)


# Real-looking credentials: since K-09 no process starts without them, in any environment.
_DB_PW, _REDIS_PW = secrets.token_hex(12), secrets.token_hex(12)
CREDS = {
    "database_url": f"postgresql+asyncpg://kural_worker:{_DB_PW}@db:5432/kural",
    "redis_url": f"redis://:{_REDIS_PW}@redis:6379/0",
}


def settings(**kw: str) -> Settings:
    return Settings(_env_file=None, kural_env="test", **{**CREDS, **kw})  # type: ignore[arg-type,call-arg]


def test_the_api_starts_with_its_secrets_and_refuses_without() -> None:
    enforce_component_secrets(settings(**GOOD_API), "api")
    for name in GOOD_API:
        bad = {**GOOD_API, name: ""}
        with pytest.raises(UnsafeConfigurationError, match=name.upper()):
            enforce_component_secrets(settings(**bad), "api")


def test_a_short_jwt_secret_is_refused() -> None:
    with pytest.raises(UnsafeConfigurationError, match="JWT_SECRET"):
        enforce_component_secrets(settings(**{**GOOD_API, "jwt_secret": "short"}), "api")


@pytest.mark.parametrize("component", ["worker", "sandbox", "maintenance"])
@pytest.mark.parametrize("name", EXECUTOR_FORBIDDEN)
def test_executor_processes_refuse_every_api_secret(component: str, name: str) -> None:
    s = settings(**{**WORKER_OK, name: "x" * 40})
    assert name.upper() in forbidden_secrets_held(s)
    with pytest.raises(UnsafeConfigurationError, match=name.upper()):
        enforce_component_secrets(s, component)


@pytest.mark.parametrize("component", ["worker", "sandbox", "maintenance"])
def test_executor_processes_start_with_none_of_them(component: str) -> None:
    s = settings(**WORKER_OK)
    assert forbidden_secrets_held(s) == []
    enforce_component_secrets(s, component)


def test_the_worker_cannot_run_without_the_keys_it_verifies_with() -> None:
    # It checks tokens and skill signatures with PUBLIC keys: those it must have.
    assert "GUARD_PUBLIC_KEYS" in " ".join(missing_required(settings(), "worker"))


def test_unknown_component_is_refused() -> None:
    with pytest.raises(UnsafeConfigurationError):
        enforce_component_secrets(settings(**GOOD_API), "executor")


def test_a_session_cannot_be_issued_without_a_real_secret() -> None:
    # The worker's JWT secret is empty, so even code running inside it cannot sign one.
    from kural.auth.jwt import issue

    for weak in ("", "short", "x" * 31):
        with pytest.raises(ValueError):
            issue(weak, "u", 900)


def test_a_celery_worker_holding_the_jwt_secret_refuses_to_start() -> None:
    """The real process: `celery worker` must exit non-zero, and say why, if JWT_SECRET
    is in its environment (a mistaken `env_file`, a copied .env)."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {n.upper() for n in EXECUTOR_FORBIDDEN}
    }
    env.update(
        KURAL_ENV="test",
        KURAL_COMPONENT="worker",
        JWT_SECRET="j" * 40,
        AUDIT_PEPPER="p" * 24,
        FIELD_ENCRYPTION_KEYS=GOOD_API["field_encryption_keys"],
        GUARD_PUBLIC_KEYS=GOOD_API["guard_public_keys"],
        SKILL_PUBLIC_KEYS=GOOD_API["skill_public_keys"],
        REDIS_URL=f"redis://:{_REDIS_PW}@127.0.0.1:1/0",
        DATABASE_URL=f"postgresql+asyncpg://kural_worker:{_DB_PW}@127.0.0.1:1/kural",
        PYTHONPATH=os.getcwd(),
    )
    with tempfile.TemporaryDirectory() as tmp:  # no repo .env to leak in
        r = subprocess.run(
            [sys.executable, "-m", "celery", "-A", "kural.executor.tasks", "worker", "-Q", "x"],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "JWT_SECRET" in out
    assert "j" * 40 not in out  # the value itself is never printed
