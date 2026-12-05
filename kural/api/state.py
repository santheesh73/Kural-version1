"""Process-wide dependencies for the API (Guard side). Built once at startup."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Protocol

from celery import Celery
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from kural.audit.store import DbAudit
from kural.auth.otp import FakeOtpSender, OtpLimits, OtpSender
from kural.auth.webauthn import Passkeys
from kural.core.clock import Clock, SystemClock
from kural.core.config import Settings
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.guard.minting import TokenMinter
from kural.guard.policy import RedisRateLimiter
from kural.guardian.pairing import FakeNotifier, GuardianNotifier
from kural.planner.planner import FakePlanner
from kural.voice.factory import build_stt, build_tts
from kural.voice.interfaces import STT, TTS


class Planner(Protocol):
    def propose(self, utterance: str, catalog: Any) -> Any: ...


class Dispatcher(Protocol):
    def dispatch(self, run_id: str) -> None: ...
    def dispatch_deletion(self, job_id: str) -> None: ...


class CeleryDispatcher:
    """API never imports the executor; it only enqueues by task name."""

    def __init__(self, broker: str) -> None:
        self._c = Celery("kural", broker=broker)

    def dispatch(self, run_id: str) -> None:
        self._c.send_task("kural.run_skill", args=[run_id])

    def dispatch_deletion(self, job_id: str) -> None:
        self._c.send_task("kural.delete_user", args=[job_id])


@dataclass
class AppState:
    settings: Settings
    redis: Redis
    sm: async_sessionmaker[AsyncSession]
    audit: DbAudit
    cipher: FieldCipher
    minter: TokenMinter | None
    skill_ring: KeyRing
    planner: Planner
    dispatcher: Dispatcher
    notifier: GuardianNotifier
    limiter: RedisRateLimiter
    passkeys: Passkeys
    otp_sender: OtpSender
    otp_limits: OtpLimits
    stt: STT
    tts: TTS
    clock: Clock = field(default_factory=SystemClock)


def otp_limits(settings: Settings) -> OtpLimits:
    return OtpLimits(
        ttl=timedelta(seconds=settings.otp_ttl_s),
        max_attempts=settings.otp_max_attempts,
        max_requests=settings.otp_max_requests,
        window=timedelta(seconds=settings.otp_window_s),
        lockout=timedelta(seconds=settings.otp_lockout_s),
    )


def build_state(settings: Settings, sm: async_sessionmaker[AsyncSession]) -> AppState:
    clock = SystemClock()
    redis = Redis.from_url(settings.redis_url)
    minter = (
        TokenMinter(
            KeyRing.parse(settings.guard_signing_keys, expected_len=32),
            clock,
            ttl_s=settings.token_ttl_s,
        )
        if settings.guard_signing_keys
        else None
    )
    return AppState(
        settings=settings,
        redis=redis,
        sm=sm,
        audit=DbAudit(sm, settings.audit_pepper.encode(), clock),
        cipher=FieldCipher(KeyRing.parse(settings.field_encryption_keys, expected_len=32)),
        minter=minter,
        skill_ring=KeyRing.parse(settings.skill_public_keys, expected_len=32),
        planner=FakePlanner(),  # TODO: LLMPlanner(ProviderLLM()) behind a flag
        dispatcher=CeleryDispatcher(settings.redis_url),
        notifier=FakeNotifier(),  # TODO: WhatsApp/web-push notifier
        limiter=RedisRateLimiter(redis),
        passkeys=Passkeys(
            redis, settings.webauthn_rp_id, settings.webauthn_rp_name, settings.webauthn_origins
        ),
        otp_sender=FakeOtpSender(),  # TODO: SMS/WhatsApp sender once the channel is chosen
        otp_limits=otp_limits(settings),
        stt=build_stt(settings),
        tts=build_tts(settings),
        clock=clock,
    )
