"""Settings, validated at startup (fail fast on missing/invalid config)."""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from kural.core.urls import with_password


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"), env_prefix="", extra="ignore"
    )

    # Fail closed (audit K-03): a deployment that forgets KURAL_ENV is production, where
    # dev-login, fake providers and placeholder secrets are refused at start-up
    # (kural/core/safety.py). Development sets KURAL_ENV=dev explicitly (.env.example).
    kural_env: Literal["dev", "test", "prod"] = "prod"
    # No credentials in these defaults, on purpose (audit K-09): the password comes from
    # DATABASE_URL itself or PGPASSWORD, and from REDIS_PASSWORD, and kural/core/safety.py
    # refuses to start without one (in every environment, dev included).
    database_url: str = "postgresql+asyncpg://kural@localhost:5432/kural"
    redis_url: str = "redis://localhost:6379/0"
    redis_password: str = ""
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    # API only (audit K-01): it signs sessions and file links. The executor worker, the
    # forge sandbox and the maintenance worker never hold it, so a compromised browser
    # process cannot mint a session. Required for the API by kural/core/safety.py.
    jwt_secret: str = ""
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
    # Signing a skill needs a passkey (not OTP) check this recent (v2 Forge step-up).
    stepup_window_s: int = 300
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
    guard_public_keys: str = ""
    # API only (server-side signing after review) + scripts/sign_skill.py. Never the worker.
    skill_signing_key: str = ""
    # Dev/test only: let an admin review their own skill (audited as a warning). Ignored
    # in prod, where two different admins are always required.
    allow_solo_review: bool = False
    skill_public_keys: str = ""
    # Guardian approval links (API only). Empty in the worker container.
    guardian_link_keys: str = ""
    guardian_link_public_keys: str = ""
    # Web Push (VAPID). Public key is served to the PWA; private key stays in the API.
    vapid_private_key: str = ""
    vapid_public_key: str = ""
    vapid_subject: str = "https://kural.invalid/contact"
    # Guardian delivery: "fake" (dev/test, in-memory outbox) or "live" (Web Push, plus
    # WhatsApp Cloud API when its credentials are set). API process only.
    guardian_notifier: Literal["fake", "live"] = "fake"
    whatsapp_phone_number_id: str = ""
    whatsapp_token: str = ""
    whatsapp_api_base: str = "https://graph.facebook.com/v21.0"
    # v2 WhatsApp channel (API only). Without the app secret every webhook is rejected.
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_media_max_bytes: int = 2_000_000
    # A message older than this is not acted on (a delayed retry must not start a run).
    whatsapp_max_message_age_s: int = 900
    # Where helper links point (the PWA origin). Tokens go in the URL fragment.
    public_app_url: str = "http://localhost:5173"
    guardian_pair_ttl_s: int = 900
    guardian_pair_max_attempts: int = 5
    # Which process this is, for the per-component secret rules in kural/core/safety.py:
    # api | worker | sandbox | maintenance. Empty = decided by the entry point (the API
    # app is "api"; a Celery process defaults to "worker").
    kural_component: Literal["", "api", "worker", "sandbox", "maintenance"] = ""
    field_encryption_keys: str = ""
    audit_pepper: str = ""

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
    # CAPTCHA handoff: long enough for the helper to get the push and answer.
    captcha_timeout_s: float = 180
    token_ttl_s: int = 60
    secret_ttl_s: int = 30
    receipt_retention_days: int = 90
    # v2 channels: message metadata (never words) is kept this long; the conversation
    # state for one channel address (dialog, run, phase) expires after this idle time.
    channel_message_retention_days: int = 30
    channel_conversation_ttl_s: int = 3600
    # Link codes (PWA -> WhatsApp/phone) live this long; wrong codes per address/hour.
    channel_link_code_ttl_s: int = 600
    channel_link_max_attempts: int = 5
    # How long a channel follows one run's events after the user's last message.
    channel_relay_timeout_s: int = 900
    # v2 phone channel (API only). Provider: none | twilio | exotel | fake (dev/test).
    telephony_provider: Literal["none", "twilio", "exotel", "fake"] = "none"
    twilio_auth_token: str = ""
    exotel_stream_secret: str = ""
    # The public https origin providers call (webhook signatures cover the exact URL).
    phone_public_base_url: str = ""
    # D4: DTMF secrets on calls only when explicitly enabled (no recording, no provider
    # transcription on the account); otherwise secret steps go to the PWA or helper.
    phone_dtmf_secrets: bool = False
    phone_pin_max_attempts: int = 5
    # K-14: the first lock is short (a forgotten digit costs minutes, and someone who
    # spoofs the number can only nuisance-lock for minutes); every further lock in a row
    # doubles, up to the cap. A strike is forgotten after a quiet day.
    phone_pin_lockout_s: int = 300
    phone_pin_lockout_max_s: int = 21_600
    phone_pin_strike_decay_s: int = 86_400
    # The helper hears about a lock at most once in this window.
    phone_pin_helper_window_s: int = 86_400
    # Cost controls.
    phone_max_call_s: int = 600
    phone_daily_seconds_per_user: int = 3600
    phone_calls_per_number_per_hour: int = 10
    phone_global_daily_seconds: int = 200_000
    # Where the maintenance process appends the audit log's head hash (K-07); empty = log only.
    audit_anchor_path: str = ""
    # Global daily caps on model calls across all users (kural/core/spend.py); 0 = off.
    # Past a cap, voice falls back to the next provider and the planner to keywords.
    spend_daily_stt_calls: int = 50_000
    spend_daily_tts_calls: int = 100_000
    spend_daily_llm_calls: int = 50_000
    # Per-user daily caps, spanning every paid provider of a kind (audit K-10): a heavy but
    # honest user (a few hundred utterances a day) fits, one account cannot spend the
    # global budget. 0 = off. Each must stay well below its global cap (checked at load).
    spend_daily_stt_per_user: int = 600
    spend_daily_tts_per_user: int = 1_500
    spend_daily_llm_per_user: int = 400
    phone_silence_prompt_s: float = 10.0
    # v2 document reader (docs/document-reader.md)
    document_max_bytes: int = 5_000_000
    document_max_pages: int = 10
    document_timeout_s: float = 40.0
    # Where files are parsed (audit K-02). A URL = the isolated parser service (its own
    # container: no secrets, no database, no egress; `kural.documents.parser_app`). Empty =
    # a confined child of this process, for a developer machine and tests; production
    # refuses it (kural/core/safety.py).
    document_parser_url: str = ""
    document_retention_days: int = 7
    documents_per_hour: int = 20
    # v2 form copilot (docs/form-copilot.md): drafts (encrypted answers) expire after
    # FORM_DRAFT_DAYS; an attachment waits in Redis (encrypted) for FORM_ATTACHMENT_HOURS.
    form_draft_days: int = 7
    form_attachment_hours: int = 24
    forms_per_hour: int = 30
    # v2 explore mode (docs/explore-mode.md): read-only browsing of registry sites when
    # no skill matches. Budgets per run; the registry is signed with the skill key.
    explore_registry_path: str = "kural/explore/official_domains.yaml"
    explore_max_pages: int = 6
    explore_time_s: int = 45
    explore_max_chars: int = 64 * 1024
    explore_per_hour: int = 10
    # v2 accessibility reports (docs/a11y-reports.md). Empty: look for axe-core in the
    # repo's node_modules (dev); the worker image sets it.
    axe_js_path: str = ""
    # v2 reminders (docs/reminders.md). Times are IST; quiet hours are the defaults a
    # user can change. A reminder is sent at most this many times before it is failed.
    reminder_hour_ist: int = 10
    reminder_max_attempts: int = 5
    reminders_max_active: int = 30
    # The once-a-minute send loop in the API process (tests drive ``deliver.tick``).
    reminders_loop: bool = True
    celery_eager: bool = False

    # Executor pacing / politeness.
    progress_heartbeat_s: float = 3.0
    step_delay_ms: int = 300
    site_lock_wait_s: float = 60.0
    download_ttl_minutes: int = 15

    # Voice. Providers are tried in order (fallback on error/timeout): fake | sarvam |
    # local. The Sarvam key is API-only (the worker never needs it).
    voice_stt_providers: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["fake"])
    voice_tts_providers: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["fake"])
    voice_timeout_s: float = 8.0
    sarvam_api_key: str = ""
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saarika:v2.5"
    sarvam_tts_model: str = "bulbul:v2"
    sarvam_tts_speaker: str = "anushka"
    voice_local_url: str = "http://voice-local:8090"
    # Per-user voice quotas (utterances / syntheses per minute).
    voice_stt_per_min: int = 40
    voice_tts_per_min: int = 60

    # v2 Phase 10: "local" = no cloud service is ever called (docs/local-mode.md). The
    # API and worker refuse to start with a cloud provider configured, and provider
    # HTTP clients refuse public hosts.
    kural_profile: Literal["cloud", "local"] = "cloud"

    # Planner. "fake" = deterministic keyword planner (dev/CI default). Real providers:
    # "openai" (any OpenAI-compatible endpoint; Groq is the chosen one), "anthropic",
    # "ollama". Endpoint, model and key come from the environment only.
    planner_provider: Literal["fake", "openai", "anthropic", "ollama"] = "fake"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_s: float = 8.0
    # On a provider outage (not on bad output) fall back to the keyword planner.
    planner_keyword_fallback: bool = True
    # Confidence bands: >= high runs; >= low asks "did you mean X?"; below asks to
    # rephrase. Planner turns per user per minute (LLM calls cost money).
    planner_confidence_high: float = 0.75
    planner_confidence_low: float = 0.4
    planner_per_min: int = 30
    # A half-finished conversation (one question at a time) is kept this long.
    dialog_ttl_s: int = 300

    # Per-IP rate limits. X-Forwarded-For is trusted only from these CIDRs (e.g. the
    # local reverse proxy); empty = use the direct peer address.
    ip_rate_limit_enabled: bool = True
    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # K-23: networks whose connections the API refuses outright. A compose network can't be
    # one-way, so the document parser, which shares a network with the API only so the API
    # can call it, could still open a connection back; this makes that a 403 before routing.
    deny_peer_cidrs: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Observability. Metrics carry no PII (route templates and status codes only).
    metrics_enabled: bool = True
    # K-16: bearer token a scraper must send. Empty = /metrics is served in development only.
    metrics_token: str = ""
    worker_metrics_port: int = 0  # 0 = off; set e.g. 9101 to expose worker metrics
    # OpenTelemetry tracing is off unless an OTLP endpoint is configured.
    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "kural"

    @field_validator(
        "cors_origins",
        "jwt_previous_secrets",
        "trusted_proxies",
        "deny_peer_cidrs",
        "webauthn_origins",
        "voice_stt_providers",
        "voice_tts_providers",
        mode="before",
    )
    @classmethod
    def _split(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @model_validator(mode="after")
    def _redis_password_into_url(self) -> Settings:
        self.redis_url = with_password(self.redis_url, self.redis_password)
        return self

    @model_validator(mode="after")
    def _a_user_cap_is_below_the_global_cap(self) -> Settings:
        # The audit's arithmetic: if one user's cap reaches the global one, one account can
        # still empty the budget. Tolerate "off" (0) on either side, nothing else.
        for kind in ("stt", "tts", "llm"):
            user = getattr(self, f"spend_daily_{kind}_per_user")
            total = getattr(self, f"spend_daily_{kind}_calls")
            if user > 0 and total > 0 and user * 10 > total:
                raise ValueError(
                    f"spend_daily_{kind}_per_user ({user}) must be at most a tenth of "
                    f"spend_daily_{kind}_calls ({total}), or one user could spend the budget"
                )
        return self

    @field_validator("trusted_proxies", "deny_peer_cidrs", mode="after")
    @classmethod
    def _proxies_are_networks(cls, v: list[str]) -> list[str]:
        # A typo here would otherwise only fail on the first request that carries the header.
        for item in v:
            ipaddress.ip_network(item, strict=False)
        return v

    @property
    def is_dev(self) -> bool:
        return self.kural_env in ("dev", "test")

    @field_validator("voice_stt_providers", "voice_tts_providers")
    @classmethod
    def _known_providers(cls, v: list[str]) -> list[str]:
        bad = [p for p in v if p not in ("fake", "sarvam", "local")]
        if bad or not v:
            raise ValueError(f"unknown voice provider(s): {bad or 'none given'}")
        return v

    @property
    def cookie_secure(self) -> bool:
        # Secure cookies everywhere except plain-http local dev/test.
        return not self.is_dev


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
