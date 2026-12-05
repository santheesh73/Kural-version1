"""Settings, validated at startup (fail fast on missing/invalid config)."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"), env_prefix="", extra="ignore"
    )

    kural_env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://kural:kural@localhost:5432/kural"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    jwt_secret: str = Field(min_length=32)
    # Rotation: tokens signed with these are still accepted until they expire (15 min).
    jwt_previous_secrets: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Access tokens are short (15 min); the refresh token (httpOnly cookie, rotated on
    # every use, bound to the device key) keeps the user signed in.
    jwt_ttl_seconds: int = 900
    refresh_ttl_days: int = 30
    # Browser-visible path of the /auth routes (the PWA reaches the API under /api).
    # The refresh cookie is scoped to it, so no other request ever carries it.
    auth_cookie_path: str = "/api/auth"
    # Sensitive changes (delete account, revoke a device, edit profile, add a passkey)
    # need a passkey/OTP check this recent.
    reauth_window_s: int = 300
    # WebAuthn relying party. Origins are exact (scheme://host[:port]).
    webauthn_rp_id: str = "localhost"
    webauthn_rp_name: str = "Kural"
    webauthn_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    # OTP fallback (channel undecided: interface + fake sender until then).
    otp_ttl_s: int = 300
    otp_max_attempts: int = 5
    otp_max_requests: int = 3
    otp_window_s: int = 900
    otp_lockout_s: int = 900
    max_request_bytes: int = 64 * 1024

    # Keys: "<version>:<base64>" comma-separated. Never committed.
    # Only the API (Guard) process gets the private key; the executor container does not.
    guard_signing_keys: str = ""
    guard_public_keys: str
    skill_signing_key: str = ""  # only needed by scripts/sign_skill.py
    skill_public_keys: str
    # Guardian approval links (API only). Empty in the worker container.
    guardian_link_keys: str = ""
    guardian_link_public_keys: str = ""
    # Web Push (VAPID). Public key is served to the PWA; private key stays in the API.
    vapid_private_key: str = ""
    vapid_public_key: str = ""
    vapid_subject: str = "https://kural.invalid/contact"
    field_encryption_keys: str
    audit_pepper: str = Field(min_length=16)

    skills_dir: str = "skills"
    proxy_url: str = ""
    proxy_allowlist_path: str = "infra/squid/allowlist.txt"
    chromium_path: str = ""
    # Dev/test only: e.g. "MAP practice.kural.local 127.0.0.1" when running without compose.
    browser_host_rules: str = ""
    practice_site_url: str = "http://localhost:8081"
    practice_site_host: str = "localhost"

    confirm_timeout_s: int = 120
    secret_timeout_s: int = 120
    token_ttl_s: int = 60
    secret_ttl_s: int = 30
    receipt_retention_days: int = 90
    celery_eager: bool = False

    # Executor pacing / politeness.
    progress_heartbeat_s: float = 3.0
    step_delay_ms: int = 300
    site_lock_wait_s: float = 60.0
    download_ttl_minutes: int = 15

    # Per-IP rate limits. X-Forwarded-For is trusted only from these CIDRs (e.g. the
    # local reverse proxy); empty = use the direct peer address.
    ip_rate_limit_enabled: bool = True
    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Observability. Metrics carry no PII (route templates and status codes only).
    metrics_enabled: bool = True
    worker_metrics_port: int = 0  # 0 = off; set e.g. 9101 to expose worker metrics
    # OpenTelemetry tracing is off unless an OTLP endpoint is configured.
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "kural"

    @field_validator(
        "cors_origins", "jwt_previous_secrets", "trusted_proxies", "webauthn_origins", mode="before"
    )
    @classmethod
    def _split(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def is_dev(self) -> bool:
        return self.kural_env in ("dev", "test")

    @property
    def cookie_secure(self) -> bool:
        # Secure cookies everywhere except plain-http local dev/test.
        return not self.is_dev


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
