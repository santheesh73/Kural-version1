"""Production safety check (audit K-03): prod is the default, and prod refuses to start
with dev switches, placeholder secrets or permissive origins."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kural.core.config import Settings
from kural.core.safety import (
    UnsafeConfigurationError,
    enforce_component_secrets,
    enforce_production_safety,
    production_problems,
)
from scripts.gen_keys import generate

ROOT = Path(__file__).resolve().parents[2]

PROD: dict[str, Any] = {
    "database_url": "postgresql+asyncpg://kural_api:s3cr3t-Pw-7f3a@db:5432/kural",
    "redis_url": "redis://:r3d1s-Pw-9c2b@redis:6379/0",
    "cors_origins": ["https://app.kural.example"],
    "webauthn_origins": ["https://app.kural.example"],
    "webauthn_rp_id": "kural.example",
    "public_app_url": "https://app.kural.example",
    "guardian_notifier": "live",
    "voice_stt_providers": ["sarvam"],
    "voice_tts_providers": ["sarvam"],
    # Explicit, so other tests' os.environ edits (e.g. the integration conftest's fake
    # telephony) can never leak into what these tests call "clean".
    "telephony_provider": "none",
    "phone_public_base_url": "",
    "browser_host_rules": "",
    "celery_eager": False,
    "allow_solo_review": False,
    "jwt_previous_secrets": [],
    "document_parser_url": "http://doc-parser:9000",
}


def prod(**over: Any) -> Settings:
    k = generate()
    keys = {
        "jwt_secret": k["JWT_SECRET"],
        "audit_pepper": k["AUDIT_PEPPER"],
        "field_encryption_keys": k["FIELD_ENCRYPTION_KEYS"],
        "guard_public_keys": k["GUARD_PUBLIC_KEYS"],
        "skill_public_keys": k["SKILL_PUBLIC_KEYS"],
    }
    return Settings(_env_file=None, **{"kural_env": "prod", **keys, **PROD, **over})  # type: ignore[arg-type,call-arg]


def test_environment_defaults_to_prod_not_dev() -> None:
    # The audit's failing test: a deployment that forgets KURAL_ENV must not be a dev stack.
    assert Settings.model_fields["kural_env"].default == "prod"


def test_a_clean_production_configuration_has_no_problems() -> None:
    assert production_problems(prod()) == []
    enforce_production_safety(prod(), "api")  # does not raise


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"allow_solo_review": True}, "ALLOW_SOLO_REVIEW"),
        ({"trusted_proxies": ["0.0.0.0/0"]}, "TRUSTED_PROXIES trusts every address"),
        ({"trusted_proxies": ["10.0.0.0/8", "::/0"]}, "TRUSTED_PROXIES trusts every address"),
        ({"guardian_notifier": "fake"}, "GUARDIAN_NOTIFIER"),
        ({"voice_stt_providers": ["fake"]}, "fake' voice provider"),
        ({"voice_tts_providers": ["sarvam", "fake"]}, "fake' voice provider"),
        ({"telephony_provider": "fake"}, "TELEPHONY_PROVIDER"),
        ({"celery_eager": True}, "CELERY_EAGER"),
        ({"document_parser_url": ""}, "DOCUMENT_PARSER_URL"),
        ({"browser_host_rules": "MAP a 127.0.0.1"}, "BROWSER_HOST_RULES"),
        ({"jwt_secret": "changeme" * 5}, "JWT_SECRET"),
        ({"jwt_secret": "dev-secret-dev-secret-dev-secret-dev"}, "JWT_SECRET"),
        ({"jwt_secret": "ab" * 20}, "JWT_SECRET"),
        ({"audit_pepper": "test" * 6}, "AUDIT_PEPPER"),
        ({"jwt_previous_secrets": ["password" * 5]}, "JWT_PREVIOUS_SECRETS"),
        (
            {"field_encryption_keys": "1:" + "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="},
            "FIELD_ENCRYPTION_KEYS",
        ),
        ({"field_encryption_keys": "1:not-base64!"}, "FIELD_ENCRYPTION_KEYS"),
        ({"field_encryption_keys": ""}, "FIELD_ENCRYPTION_KEYS"),
        ({"guard_public_keys": ""}, "GUARD_PUBLIC_KEYS"),
        ({"skill_public_keys": ""}, "SKILL_PUBLIC_KEYS"),
        ({"cors_origins": ["*"]}, "wildcard"),
        ({"cors_origins": ["https://*.kural.example"]}, "wildcard"),
        ({"cors_origins": ["http://localhost:5173"]}, "non-https origin"),
        ({"cors_origins": []}, "CORS_ORIGINS is empty"),
        ({"webauthn_origins": ["http://app.kural.example"]}, "WEBAUTHN_ORIGINS"),
        ({"webauthn_rp_id": "localhost"}, "WEBAUTHN_RP_ID"),
        ({"public_app_url": "http://app.kural.example"}, "PUBLIC_APP_URL"),
        (
            {"telephony_provider": "twilio", "phone_public_base_url": "http://x.example"},
            "PHONE_PUBLIC",
        ),
    ],
)
def test_prod_refuses_each_unsafe_setting(over: dict[str, Any], needle: str) -> None:
    s = prod(**over)
    problems = production_problems(s)
    assert any(needle in p for p in problems), problems
    with pytest.raises(UnsafeConfigurationError) as e:
        enforce_production_safety(s, "api")
    assert needle in str(e.value)


@pytest.mark.parametrize("env", ["dev", "test"])
def test_dev_and_test_are_not_checked(env: str) -> None:
    s = prod(kural_env=env, allow_solo_review=True, jwt_secret="changeme" * 5, cors_origins=["*"])
    assert production_problems(s) == []
    enforce_production_safety(s, "api")


def test_every_problem_is_reported_at_once() -> None:
    s = prod(allow_solo_review=True, cors_origins=["*"], jwt_secret="changeme" * 5)
    assert len(production_problems(s)) >= 3


def test_a_real_generated_secret_is_never_mistaken_for_a_placeholder() -> None:
    # No false refusals: 300 fresh `make keys` outputs all pass.
    for _ in range(300):
        assert production_problems(prod()) == []


class _NoDb:
    """Stand-in for the session factory: dev-login must answer 404 before it touches it."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *a: object) -> None:
        return None


def test_the_api_will_not_start_unsafe_in_prod_and_dev_login_is_off_when_safe() -> None:
    from types import SimpleNamespace

    from kural.api.app import create_app

    with pytest.raises(UnsafeConfigurationError):
        create_app(prod(allow_solo_review=True))
    # Safe prod: the app builds, /auth/dev-login does not work for anyone, and the API
    # docs are not mounted.
    s = prod(ip_rate_limit_enabled=False, metrics_enabled=False)
    st: Any = SimpleNamespace(settings=s, sm=lambda: _NoDb())
    c = TestClient(create_app(s, state=st))
    assert c.post("/auth/dev-login", json={"display_name": "x", "admin": True}).status_code == 404
    assert c.get("/docs").status_code == 404
    assert c.get("/openapi.json").status_code == 404


def _import_worker(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    base = {
        k: v
        for k, v in __import__("os").environ.items()
        if k not in ("KURAL_ENV", "JWT_SECRET", "AUDIT_PEPPER")
    }
    # Run from an empty directory: the repo's own .env (KURAL_ENV=dev) must not leak in.
    return subprocess.run(
        [sys.executable, "-c", "import kural.executor.tasks"],
        cwd=tempfile.gettempdir(),
        env={**base, "PYTHONPATH": str(ROOT), **env},
        capture_output=True,
        text=True,
    )


def test_the_worker_refuses_to_start_in_prod_with_an_unsafe_configuration() -> None:
    k = generate()
    common = {
        "JWT_SECRET": k["JWT_SECRET"],
        "AUDIT_PEPPER": k["AUDIT_PEPPER"],
        "FIELD_ENCRYPTION_KEYS": k["FIELD_ENCRYPTION_KEYS"],
        "GUARD_PUBLIC_KEYS": k["GUARD_PUBLIC_KEYS"],
        "SKILL_PUBLIC_KEYS": k["SKILL_PUBLIC_KEYS"],
        "KURAL_ENV": "prod",
        "CORS_ORIGINS": "https://app.kural.example",
        "WEBAUTHN_ORIGINS": "https://app.kural.example",
        "WEBAUTHN_RP_ID": "kural.example",
        "PUBLIC_APP_URL": "https://app.kural.example",
    }
    bad = _import_worker({**common, "ALLOW_SOLO_REVIEW": "true"})
    assert bad.returncode != 0
    assert "refusing to start in production" in bad.stderr
    # With the default env (no KURAL_ENV at all) the same placeholder is refused too.
    default = _import_worker(
        {**{k_: v for k_, v in common.items() if k_ != "KURAL_ENV"}, "JWT_SECRET": "changeme" * 5}
    )
    assert default.returncode != 0 and "JWT_SECRET" in default.stderr


def test_a_specific_trusted_proxy_is_fine_and_a_typo_fails_at_load() -> None:
    assert production_problems(prod(trusted_proxies=["172.31.250.10/32", "10.0.0.0/8"])) == []
    with pytest.raises(ValueError, match="does not appear to be an IPv4 or IPv6 network"):
        prod(trusted_proxies=["not-an-address"])


# --- the API is not the schema owner (audit K-07) -------------------------------------------


def test_prod_refuses_an_api_that_connects_as_the_schema_owner() -> None:
    owner = "postgresql+asyncpg://kural:s3cr3t-Pw-7f3a@db:5432/kural"
    problems = production_problems(prod(database_url=owner), "api")
    assert any("kural_api" in p for p in problems)
    # the executor roles have their own logins and are not checked against the API's role
    assert not any(
        "kural_api" in p for p in production_problems(prod(database_url=owner), "worker")
    )


@pytest.mark.parametrize("name", ["POSTGRES_PASSWORD", "OWNER_DATABASE_URL"])
def test_the_api_refuses_to_start_holding_the_owner_credential(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, "x" * 30)
    s = prod(
        kural_env="dev", redis_url="redis://:" + generate()["REDIS_PASSWORD"] + "@redis:6379/0"
    )
    with pytest.raises(UnsafeConfigurationError, match=name):
        enforce_component_secrets(s, "api")
    monkeypatch.delenv(name)
    enforce_component_secrets(s, "api")  # and without it, it starts
