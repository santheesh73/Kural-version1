from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kural.api.middleware import (
    HardeningMiddleware,
    IpRateLimitMiddleware,
    MetricsMiddleware,
    PeerDenyMiddleware,
)
from kural.api.routers import (
    admin,
    admin_skills,
    auth,
    channels,
    dev_channels,
    documents,
    explore_admin,
    files,
    forge,
    forms,
    guardian,
    health,
    me,
    metrics,
    phone,
    receipts,
    reminders,
    runs,
    scam,
    voice,
)
from kural.api.state import AppState, build_state
from kural.core.config import Settings, get_settings
from kural.core.logging import configure_logging
from kural.core.observability import setup_tracing
from kural.core.profile import self_check
from kural.core.safety import enforce_component_secrets, enforce_production_safety
from kural.db.session import sessionmaker


def create_app(settings: Settings | None = None, state: AppState | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Local profile: refuse to start with any cloud provider (docs/local-mode.md).
    self_check(settings)
    # The API must hold its secrets (JWT, keys); other processes must not (K-01).
    enforce_component_secrets(settings, "api")
    # Production: refuse dev switches, placeholder secrets and permissive origins (K-03).
    enforce_production_safety(settings, "api")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        if not hasattr(app.state, "kural"):
            app.state.kural = state or build_state(settings, sessionmaker())
        ticker = None
        if settings.reminders_loop:
            from kural.reminders.deliver import loop

            ticker = asyncio.create_task(loop(app.state.kural))
        yield
        if ticker is not None:
            ticker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ticker
        await app.state.kural.redis.aclose()

    app = FastAPI(
        title="Kural API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_dev else None,
        # Operation ids = route function names: the generated TS client uses them as
        # method names (scripts/gen_ts_client.py).
        generate_unique_id_function=lambda route: route.name,
    )
    if state is not None:
        app.state.kural = state
    # Document uploads (base64 JSON) get their own cap; every other body keeps the small one.
    upload_max = settings.document_max_bytes * 4 // 3 + 4096
    app.add_middleware(
        HardeningMiddleware, max_bytes=settings.max_request_bytes, upload_max_bytes=upload_max
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # Credentials: the refresh cookie. Origins are an explicit list (never "*").
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Kural-Device"],
    )
    if settings.ip_rate_limit_enabled:
        app.add_middleware(
            IpRateLimitMiddleware,
            pepper=settings.audit_pepper.encode(),
            trusted_proxies=settings.trusted_proxies,
        )
    if settings.metrics_enabled:
        app.add_middleware(MetricsMiddleware)
        app.include_router(metrics.router)
    if settings.deny_peer_cidrs:
        # Added last, so it is outermost: a refused peer reaches nothing else.
        app.add_middleware(PeerDenyMiddleware, networks=settings.deny_peer_cidrs)
    if setup_tracing(f"{settings.otel_service_name}-api", settings.otel_exporter_otlp_endpoint):
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
    for r in (
        health.router,
        auth.router,
        me.router,
        runs.router,
        receipts.router,
        admin.router,
        admin_skills.router,
        guardian.router,
        scam.router,
        files.router,
        voice.router,
        dev_channels.router,
        channels.router,
        phone.router,
        documents.router,
        forms.router,
        forge.router,
        reminders.router,
        explore_admin.router,
    ):
        app.include_router(r)
    return app
