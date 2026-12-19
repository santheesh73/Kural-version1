"""Process-wide dependencies for the API (Guard side). Built once at startup."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

from celery import Celery
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from kural.audit.store import DbAudit
from kural.auth.otp import FakeOtpSender, OtpLimits, OtpSender
from kural.auth.webauthn import Passkeys
from kural.channels.phone.providers import Exotel, FakeProvider, Provider, Twilio
from kural.channels.whatsapp.adapter import WhatsAppAdapter
from kural.core.clock import Clock, SystemClock
from kural.core.config import Settings
from kural.core.schedule import MAINTENANCE_QUEUE
from kural.core.spend import SpendCap
from kural.crypto.fields import FieldCipher
from kural.crypto.keyring import KeyRing
from kural.guard.minting import TokenMinter
from kural.guard.policy import RedisRateLimiter
from kural.guardian.notify import (
    FakeNotifier,
    Notifier,
    RoutingNotifier,
    WebPushNotifier,
    WhatsAppNotifier,
)
from kural.llm.factory import build_planner
from kural.planner.planner import Planner
from kural.voice.factory import build_stt, build_tts
from kural.voice.interfaces import STT, TTS


class Dispatcher(Protocol):
    def dispatch(self, run_id: str) -> None: ...
    def dispatch_deletion(self, job_id: str) -> None: ...
    def dispatch_probe(self, item_id: str) -> None: ...
    def dispatch_sandbox(self, submission_id: str) -> None: ...
    def dispatch_explore(self, run_id: str) -> None: ...


class CeleryDispatcher:
    """API never imports the executor; it only enqueues by task name."""

    def __init__(self, broker: str) -> None:
        self._c = Celery("kural", broker=broker)

    def dispatch(self, run_id: str) -> None:
        self._c.send_task("kural.run_skill", args=[run_id])

    def dispatch_deletion(self, job_id: str) -> None:
        self._c.send_task("kural.delete_user", args=[job_id], queue=MAINTENANCE_QUEUE)

    def dispatch_probe(self, item_id: str) -> None:
        # Re-check a repair proposal in a fresh browser context (read skills only).
        self._c.send_task("kural.repair_probe", args=[item_id])

    def dispatch_sandbox(self, submission_id: str) -> None:
        # Test a Forge submission on its own fixtures, on the isolated "forge" queue.
        self._c.send_task("kural.forge_sandbox", args=[submission_id], queue="forge")

    def dispatch_explore(self, run_id: str) -> None:
        # A read-only explore run, on the executor worker (browser + egress proxy).
        self._c.send_task("kural.explore_run", args=[run_id])


@dataclass
class AppState:
    settings: Settings
    redis: Redis
    sm: async_sessionmaker[AsyncSession]
    audit: DbAudit
    cipher: FieldCipher
    minter: TokenMinter | None
    skill_ring: KeyRing
    # Only the API holds this (server-side signing after two-person review); worker and
    # beat get an empty SKILL_SIGNING_KEY, so they can never sign anything.
    skill_signing_ring: KeyRing | None
    planner: Planner
    dispatcher: Dispatcher
    notifier: Notifier
    limiter: RedisRateLimiter
    passkeys: Passkeys
    otp_sender: OtpSender
    otp_limits: OtpLimits
    stt: STT
    tts: TTS
    clock: Clock = field(default_factory=SystemClock)
    # v2 channels. None when the WhatsApp channel isn't configured (webhooks then 503).
    whatsapp: WhatsAppAdapter | None = None
    # The telephony provider, or None when phone calls are off.
    phone: Provider | None = None
    # Web Push for the user's own reminders (a fake outbox in dev/test), or None.
    reminder_push: Notifier | None = None
    # Background tasks (channel event followers), held so they aren't garbage-collected.
    background: set[asyncio.Task[None]] = field(default_factory=set)


def otp_limits(settings: Settings) -> OtpLimits:
    return OtpLimits(
        ttl=timedelta(seconds=settings.otp_ttl_s),
        max_attempts=settings.otp_max_attempts,
        max_requests=settings.otp_max_requests,
        window=timedelta(seconds=settings.otp_window_s),
        lockout=timedelta(seconds=settings.otp_lockout_s),
    )


def _push_allowed(settings: Settings) -> bool:
    # Browsers' push services are cloud services: never in the local profile.
    return bool(
        settings.vapid_private_key
        and settings.vapid_public_key
        and settings.kural_profile != "local"
    )


def build_notifier(settings: Settings) -> Notifier:
    """Fake outbox only in dev/test; anywhere else always the real channels (a missing
    credential just disables that channel, and approvals then expire: fail closed)."""
    if settings.guardian_notifier == "fake" and settings.is_dev:
        return FakeNotifier()
    push = (
        WebPushNotifier(
            settings.vapid_private_key, settings.vapid_public_key, settings.vapid_subject
        )
        if _push_allowed(settings)
        else None
    )
    wa = (
        WhatsAppNotifier(
            settings.whatsapp_phone_number_id, settings.whatsapp_token, settings.whatsapp_api_base
        )
        if settings.whatsapp_phone_number_id and settings.whatsapp_token
        else None
    )
    return RoutingNotifier(push=push, whatsapp=wa)


def build_reminder_push(settings: Settings) -> Notifier | None:
    if settings.guardian_notifier == "fake" and settings.is_dev:
        return FakeNotifier()
    if _push_allowed(settings):
        return WebPushNotifier(
            settings.vapid_private_key, settings.vapid_public_key, settings.vapid_subject
        )
    return None


def build_whatsapp(settings: Settings, redis: Redis) -> WhatsAppAdapter | None:
    """The WhatsApp channel needs all three: sender id, token and the webhook secret
    (without the secret no delivery could be verified, so the channel stays off)."""
    if not (
        settings.whatsapp_phone_number_id
        and settings.whatsapp_token
        and settings.whatsapp_app_secret
    ):
        return None
    return WhatsAppAdapter(
        phone_number_id=settings.whatsapp_phone_number_id,
        token=settings.whatsapp_token,
        base_url=settings.whatsapp_api_base,
        redis=redis,
        pepper=settings.audit_pepper,
        media_max_bytes=settings.whatsapp_media_max_bytes,
    )


def build_phone(settings: Settings) -> Provider | None:
    """The fake provider (unsigned webhooks) exists only in dev/test."""
    p = settings.telephony_provider
    if p == "twilio" and settings.twilio_auth_token:
        return Twilio(settings.twilio_auth_token)
    if p == "exotel" and settings.exotel_stream_secret:
        return Exotel(settings.exotel_stream_secret)
    if p == "fake" and settings.is_dev:
        return FakeProvider()
    return None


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
    cap = SpendCap(
        redis,
        {
            "stt": settings.spend_daily_stt_calls,
            "tts": settings.spend_daily_tts_calls,
            "llm": settings.spend_daily_llm_calls,
        },
        {
            "stt": settings.spend_daily_stt_per_user,
            "tts": settings.spend_daily_tts_per_user,
            "llm": settings.spend_daily_llm_per_user,
        },
    )
    return AppState(
        settings=settings,
        redis=redis,
        sm=sm,
        audit=DbAudit(sm, settings.audit_pepper.encode(), clock),
        cipher=FieldCipher(KeyRing.parse(settings.field_encryption_keys, expected_len=32)),
        minter=minter,
        skill_ring=KeyRing.parse(settings.skill_public_keys, expected_len=32),
        skill_signing_ring=(
            KeyRing.parse(settings.skill_signing_key, expected_len=32)
            if settings.skill_signing_key
            else None
        ),
        planner=build_planner(settings, cap),
        dispatcher=CeleryDispatcher(settings.redis_url),
        notifier=build_notifier(settings),
        limiter=RedisRateLimiter(redis),
        passkeys=Passkeys(
            redis, settings.webauthn_rp_id, settings.webauthn_rp_name, settings.webauthn_origins
        ),
        otp_sender=FakeOtpSender(),  # TODO: SMS/WhatsApp sender once the channel is chosen
        otp_limits=otp_limits(settings),
        stt=build_stt(settings, cap),
        tts=build_tts(settings, cap),
        clock=clock,
        whatsapp=build_whatsapp(settings, redis),
        reminder_push=build_reminder_push(settings),
        phone=build_phone(settings),
    )
