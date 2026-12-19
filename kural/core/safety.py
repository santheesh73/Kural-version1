"""Production safety check (audit K-03).

``KURAL_ENV`` defaults to ``prod``. In prod the API, the worker and beat refuse to start
while any development convenience is switched on, or while a secret looks like a
placeholder. The point is that a deployment which forgot something fails loudly at
start-up instead of running wide open: ``/auth/dev-login`` (a session for any display
name, optionally an admin) is the clearest example, but it is only one of the things
this refuses.

``dev`` and ``test`` are never checked here (that is what they are for); they log one
loud line so a development stack is never mistaken for a safe one.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import logging
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from kural.core.config import Settings
from kural.core.urls import password_of, weakness
from kural.db.owner import API_ROLE

log = logging.getLogger("kural.safety")

# Values people paste into a .env to "just make it start". A real secret is never one of
# these, and never made of only a handful of distinct characters.
_PLACEHOLDERS = (
    "changeme",
    "change-me",
    "change_me",
    "secret",
    "password",
    "dev",
    "test",
    "example",
    "placeholder",
    "insecure",
    "default",
    "kural",
    "xxxxxxxx",
    "00000000",
)


class UnsafeConfigurationError(RuntimeError):
    """Production start-up refused: the configuration is unsafe."""


def _weak_secret(value: str) -> str | None:
    """Why ``value`` can't be a real secret, or None."""
    v = value.strip().lower()
    if not v:
        return "is empty"
    # Prefix/equality only: a random 64-character secret may contain "dev" by chance.
    if any(v == p or v.startswith(p) for p in _PLACEHOLDERS):
        return "looks like a placeholder"
    if len(set(v)) < 10:
        return "has too few distinct characters"
    return None


def _weak_aes_keys(keys: str) -> str | None:
    """``<version>:<base64>`` list; every key must be 32 random-looking bytes."""
    if not keys.strip():
        return "is empty"
    for part in keys.split(","):
        _, _, b64 = part.strip().partition(":")
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            return "is not valid base64"
        if len(raw) != 32:
            return "is not 32 bytes"
        if len(set(raw)) < 8:
            return "is a repeating pattern, not a random key"
    return None


def _not_https(url: str) -> bool:
    return urlsplit(url).scheme != "https"


# --------------------------------------------------------------------------------------
# Per-process secrets (audit K-01). The browser-facing executor reads hostile pages, so
# it holds only what it needs to run a signed skill and nothing that could be used to act
# as a user or approve its own step: no JWT secret (sessions, file links), no Guard or
# skill private key, no helper-link key, no provider keys. These are refused in EVERY
# environment, not just prod, because "dev" is where the mistake gets made.

# Settings fields no executor-class process may hold. Values are never printed.
EXECUTOR_FORBIDDEN: tuple[str, ...] = (
    "jwt_secret",
    "jwt_previous_secrets",
    "guard_signing_keys",
    "skill_signing_key",
    "guardian_link_keys",
    "vapid_private_key",
    "llm_api_key",
    "sarvam_api_key",
    "whatsapp_token",
    "whatsapp_app_secret",
    "whatsapp_verify_token",
    "twilio_auth_token",
    "exotel_stream_secret",
)

# What each component must have to start (everything else is optional). The API's
# `jwt_secret` was a hard pydantic requirement before K-01; it stays one, here.
REQUIRED: dict[str, tuple[str, ...]] = {
    "api": (
        "jwt_secret",
        "audit_pepper",
        "field_encryption_keys",
        "guard_public_keys",
        "skill_public_keys",
    ),
    # Runs skills: decrypts the user's saved values, verifies skill and token signatures.
    "worker": ("audit_pepper", "field_encryption_keys", "guard_public_keys", "skill_public_keys"),
    # Tests community drafts on fixtures: audit rows only, no user data, no keys.
    "sandbox": ("audit_pepper",),
    # Retention and account erasure: deletes rows, never decrypts them.
    "maintenance": ("audit_pepper",),
}
_MIN_LEN = {"jwt_secret": 32, "audit_pepper": 16}
# Credentials of the database's schema owner: for migrations only (kural/db/owner.py).
OWNER_ONLY_ENV: tuple[str, ...] = ("POSTGRES_PASSWORD", "OWNER_DATABASE_URL")


def forbidden_secrets_held(s: Settings) -> list[str]:
    """Names (never values) of executor-forbidden secrets this process holds."""
    return [n.upper() for n in EXECUTOR_FORBIDDEN if getattr(s, n)]


def missing_required(s: Settings, component: str) -> list[str]:
    out = []
    for n in REQUIRED[component]:
        v = getattr(s, n)
        if not v or len(v) < _MIN_LEN.get(n, 1):
            need = f" (at least {_MIN_LEN[n]} characters)" if n in _MIN_LEN else ""
            out.append(f"{n.upper()}{need}")
    return out


def credential_problems(
    s: Settings, component: str, environ: Mapping[str, str] | None = None
) -> list[str]:
    """Redis and Postgres must be reached with a real password (audit K-09).

    Checked in EVERY environment, dev and test included: Redis holds the 30-second secrets,
    confirmation tokens and replay nonces, so "no password on the dev stack" is how a
    password-less Redis ends up behind a real one. The password may sit in the URL or, for
    the least-privilege executor roles, in ``PGPASSWORD`` (kural/db/roles.py, K-01).
    """
    env = os.environ if environ is None else environ
    out: list[str] = []
    bad = weakness(password_of(s.redis_url))
    if not password_of(s.redis_url):
        out.append("REDIS_PASSWORD (or a password in REDIS_URL) is not set")
    elif bad:
        out.append(f"the Redis password is {bad}")
    if component != "beat":  # the scheduler talks to Redis alone
        db_pw = password_of(s.database_url) or env.get("PGPASSWORD", "")
        bad = weakness(db_pw)
        if not db_pw:
            out.append("the database password (in DATABASE_URL or PGPASSWORD) is not set")
        elif bad:
            out.append(f"the database password is {bad}")
    return out


def enforce_component_secrets(s: Settings, component: str) -> None:
    """Fail fast: the API must have its secrets; every other process must NOT have the
    API's. Called first thing at start-up (all environments)."""
    if component not in REQUIRED:
        raise UnsafeConfigurationError(f"unknown component {component!r}")
    missing = missing_required(s, component)
    if missing:
        raise UnsafeConfigurationError(
            f"{component}: missing required setting(s): {', '.join(missing)}"
        )
    weak = credential_problems(s, component)
    if weak:
        raise UnsafeConfigurationError(
            f"{component}: refusing to start without proper database/Redis credentials: "
            + "; ".join(weak)
            + ". `make keys` generates them."
        )
    if component == "api":
        # The API must not hold the schema owner's login (audit K-07): with it, a bug or a
        # stolen API process could switch the audit log's triggers off and rewrite history.
        owner = [n for n in OWNER_ONLY_ENV if (os.environ.get(n) or "")]
        if owner:
            raise UnsafeConfigurationError(
                f"api: refusing to start holding the database owner's credential(s): "
                f"{', '.join(owner)}. Only the migration step gets .env.postgres; the API "
                f"connects as {API_ROLE}."
            )
    if component != "api":
        held = forbidden_secrets_held(s)
        if held:
            raise UnsafeConfigurationError(
                f"{component}: refusing to start holding secret(s) it must never have: "
                f"{', '.join(held)}. Give this process only its own env file "
                "(.env.worker / .env.sandbox / .env.maint), never .env.local."
            )


def production_problems(s: Settings, component: str = "api") -> list[str]:
    """Every reason ``s`` is unsafe for production (empty list = safe). Pure function of
    the settings, so it can be tested without starting anything."""
    if s.kural_env != "prod":
        return []
    out: list[str] = []

    # 1. Development switches. Each one opens a door that production must not have.
    if s.allow_solo_review:
        out.append("ALLOW_SOLO_REVIEW is on (one admin could approve their own skill)")
    if s.guardian_notifier == "fake":
        out.append("GUARDIAN_NOTIFIER=fake (helper approvals would go to an in-memory outbox)")
    if "fake" in s.voice_stt_providers or "fake" in s.voice_tts_providers:
        out.append(
            "a 'fake' voice provider is configured (VOICE_STT_PROVIDERS/VOICE_TTS_PROVIDERS)"
        )
    if s.telephony_provider == "fake":
        out.append("TELEPHONY_PROVIDER=fake (test-only phone provider)")
    if s.celery_eager:
        out.append("CELERY_EAGER is on (tasks would run inside the API process)")
    if s.browser_host_rules:
        out.append("BROWSER_HOST_RULES is set (it remaps hostnames in the browser; dev only)")

    # 2. Keys and secrets: not placeholders, not repeating patterns.
    for name, value in (("JWT_SECRET", s.jwt_secret), ("AUDIT_PEPPER", s.audit_pepper)):
        why = _weak_secret(value)
        if why:
            out.append(f"{name} {why}")
    # Optional, but if set it is the only thing between the internet and /metrics (K-16).
    if s.metrics_token:
        why = _weak_secret(s.metrics_token)
        if why:
            out.append(f"METRICS_TOKEN {why}")
    for i, prev in enumerate(s.jwt_previous_secrets):
        why = _weak_secret(prev)
        if why:
            out.append(f"JWT_PREVIOUS_SECRETS[{i}] {why}")
    why = _weak_aes_keys(s.field_encryption_keys)
    if why:
        out.append(f"FIELD_ENCRYPTION_KEYS {why}")
    if not s.guard_public_keys.strip():
        out.append("GUARD_PUBLIC_KEYS is empty (confirmation tokens could not be verified)")
    if not s.skill_public_keys.strip():
        out.append("SKILL_PUBLIC_KEYS is empty (skills could not be verified)")

    # A trusted proxy that matches every address lets any client pick its own IP with a
    # header, which switches the per-IP limits off (audit K-08).
    for cidr in s.trusted_proxies:
        if ipaddress.ip_network(cidr, strict=False).prefixlen == 0:
            out.append(f"TRUSTED_PROXIES trusts every address ({cidr})")

    # 3. Browser-facing origins: exact https origins, no wildcard, no localhost.
    if not s.cors_origins:
        out.append("CORS_ORIGINS is empty")
    for o in s.cors_origins:
        if "*" in o:
            out.append(f"CORS_ORIGINS contains a wildcard ({o})")
        elif _not_https(o):
            out.append(f"CORS_ORIGINS has a non-https origin ({o})")
    for o in s.webauthn_origins:
        if "*" in o or _not_https(o):
            out.append(f"WEBAUTHN_ORIGINS has a non-https origin ({o})")
    if s.webauthn_rp_id in ("localhost", "127.0.0.1", ""):
        out.append("WEBAUTHN_RP_ID is localhost (passkeys would be bound to the wrong site)")
    if _not_https(s.public_app_url):
        out.append("PUBLIC_APP_URL is not https (helper links would travel in clear text)")
    if s.telephony_provider in ("twilio", "exotel") and _not_https(s.phone_public_base_url):
        out.append("PHONE_PUBLIC_BASE_URL is not https")

    # 3a. The API's database login may read and write rows but never change the schema or the
    #     audit log's triggers (K-07). Connecting as the owner would undo that.
    if component == "api":
        user = urlsplit(s.database_url).username or ""
        if user != API_ROLE:
            out.append(
                f"DATABASE_URL connects as {user or 'no user'!r}; the API must use the "
                f"non-owner role {API_ROLE!r} (kural/db/roles.py)"
            )

    # 3b. Hostile files are parsed in their own container, never inside the API (K-02).
    if component == "api":
        if not s.document_parser_url:
            out.append(
                "DOCUMENT_PARSER_URL is empty (documents would be parsed inside the API "
                "process, next to the Guard key; use the isolated parser service)"
            )
        if os.environ.get("KURAL_PARSER_SANDBOX", "required") != "required":
            out.append(
                "KURAL_PARSER_SANDBOX is not 'required' (the parsing child may run unconfined)"
            )

    # 4. Debug surfaces: the interactive API docs are tied to dev, never to prod.
    #    (FastAPI docs/openapi are only mounted when is_dev; assert that stays true.)
    if s.is_dev:  # pragma: no cover - defensive: kural_env == "prod" above
        out.append("is_dev is true in prod (dev-login and API docs would be live)")
    return out


def enforce_production_safety(s: Settings, component: str) -> None:
    """Call first thing at start-up of every Kural process."""
    problems = production_problems(s, component)
    if problems:
        bullet = "\n  - ".join(problems)
        raise UnsafeConfigurationError(
            f"{component}: refusing to start in production with an unsafe configuration:\n"
            f"  - {bullet}\n"
            "Fix the values above, or set KURAL_ENV=dev for a local development stack."
        )
    if s.is_dev:
        log.warning(
            "%s starting with KURAL_ENV=%s: dev-login, API docs and fake providers are enabled; "
            "never expose this stack to a network",
            component,
            s.kural_env,
        )


# The document parser holds NOTHING of Kural's: no keys, no database login, no tokens. It
# is a pure function bytes -> words (kural/documents/parser_app.py), so an environment that
# carries any of these means a mistaken env_file and the service refuses to start.
PARSER_FORBIDDEN_ENV: tuple[str, ...] = (
    *(n.upper() for n in EXECUTOR_FORBIDDEN),
    "AUDIT_PEPPER",
    "FIELD_ENCRYPTION_KEYS",
    "GUARD_PUBLIC_KEYS",
    "SKILL_PUBLIC_KEYS",
    "DATABASE_URL",
    "PGPASSWORD",
    "REDIS_PASSWORD",
    "WORKER_DB_PASSWORD",
    "SANDBOX_DB_PASSWORD",
    "MAINT_DB_PASSWORD",
)


def parser_environment_problems(environ: Mapping[str, str]) -> list[str]:
    """Names (never values) of secrets present in the parser service's environment."""
    return [n for n in PARSER_FORBIDDEN_ENV if environ.get(n)]
