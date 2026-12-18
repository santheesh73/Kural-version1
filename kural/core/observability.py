"""Prometheus metrics and opt-in OpenTelemetry tracing.

Labels are limited to route templates, methods, status codes, skill ids and outcomes:
never paths with ids, slot values, user ids or anything typed by a user.
"""

from __future__ import annotations

import logging

from prometheus_client import Counter, Gauge, Histogram

log = logging.getLogger("kural.observability")

HTTP_REQUESTS = Counter("kural_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("kural_http_request_seconds", "HTTP request latency", ["method", "route"])
RUNS = Counter("kural_runs_total", "Finished runs", ["skill_id", "outcome"])
RUN_SECONDS = Histogram(
    "kural_run_seconds", "Run duration", ["skill_id"], buckets=(1, 2, 5, 10, 20, 30, 60, 120)
)
TOKENS_MINTED = Counter("kural_tokens_minted_total", "Confirmation tokens minted", ["kind"])
GUARD_MISMATCH = Counter("kural_guard_mismatch_total", "Guard/executor hash mismatches")
VOICE_FALLBACKS = Counter(
    "kural_voice_fallbacks_total", "Voice provider failures that fell through", ["kind", "provider"]
)
VOICE_SECONDS = Histogram(
    "kural_voice_seconds",
    "Voice provider latency",
    ["kind", "provider"],
    buckets=(0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 10),
)

LLM_SECONDS = Histogram(
    "kural_llm_seconds",
    "Planner LLM call latency",
    ["provider"],
    buckets=(0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 10),
)
PLANNER_OUTCOMES = Counter("kural_planner_outcomes_total", "Planner/dialog outcomes", ["outcome"])


def setup_tracing(service: str, endpoint: str) -> bool:
    """Enable OTLP/HTTP tracing when an endpoint is configured. Off by default."""
    if not endpoint:
        return False
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    log.info("otel tracing enabled")
    return True


# v2 phone channel: spend guards are metrics (alerts are set on them), never a third party.
CALL_SECONDS = Counter("kural_call_seconds_total", "Phone call seconds", ["provider"])
CALLS = Counter("kural_calls_total", "Phone calls by how they ended", ["provider", "outcome"])
# v2 cost pass: global daily caps on model calls (kural/core/spend.py).
SPEND_REFUSED = Counter(
    "kural_spend_refused_total", "Model calls refused by the global daily cap", ["kind"]
)
SPEND_USER_REFUSED = Counter(
    "kural_spend_user_refused_total", "Model calls refused by a user's own daily cap", ["kind"]
)
SPEND_UNATTRIBUTED = Counter(
    "kural_spend_unattributed_total", "Model calls made with no user to charge them to", ["kind"]
)
SPEND_USED = Gauge("kural_spend_used", "Model calls counted against today's cap", ["kind"])
REMINDERS = Counter(
    "kural_reminders_total", "Reminder sends by channel and outcome", ["channel", "outcome"]
)
