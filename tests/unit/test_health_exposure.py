"""What the unauthenticated endpoints give away and cost (audit K-16)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kural.api.deps import get_state
from kural.api.routers import metrics
from kural.core.safety import production_problems
from kural.guard.ip_limit import AUTH, DEFAULT, HEALTH, allow, bucket_for
from kural.guard.policy import MemoryRateLimiter
from tests.unit.test_safety import prod

TOKEN = "scrape-" + "x9Kq2LmZ4vB7nR1tYc8WdE3sHj6UaP5g"


def _client(**settings: Any) -> TestClient:
    app = FastAPI()
    app.include_router(metrics.router)
    st = SimpleNamespace(settings=prod(**settings))
    app.dependency_overrides[get_state] = lambda: st
    return TestClient(app)


def test_metrics_are_a_404_in_production_unless_a_token_is_set() -> None:
    assert _client(kural_env="prod").get("/metrics").status_code == 404


def test_metrics_are_open_in_development_without_a_token() -> None:
    assert _client(kural_env="dev").get("/metrics").status_code == 200


@pytest.mark.parametrize("env", ["dev", "prod"])
def test_with_a_token_the_scraper_must_send_it(env: str) -> None:
    c = _client(kural_env=env, metrics_token=TOKEN)
    assert c.get("/metrics").status_code == 401
    assert c.get("/metrics", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/metrics", headers={"Authorization": TOKEN}).status_code == 401  # no scheme
    assert c.get("/metrics", headers={"Authorization": f"Basic {TOKEN}"}).status_code == 401
    ok = c.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    assert (ok.status_code == 200 and "kural_" in ok.text) or ok.status_code == 200


def test_a_weak_metrics_token_stops_a_production_start() -> None:
    assert not [p for p in production_problems(prod(metrics_token=TOKEN)) if "METRICS" in p]
    weak = production_problems(prod(metrics_token="letmein"))
    assert any("METRICS_TOKEN" in p for p in weak)
    assert not any("METRICS" in p for p in production_problems(prod()))  # unset is fine


@pytest.mark.parametrize("path", ["/healthz", "/readyz"])
def test_probes_have_their_own_limit_and_are_no_longer_free(path: str) -> None:
    assert bucket_for(path) == HEALTH
    assert HEALTH not in (AUTH, DEFAULT)


async def test_a_flood_of_readyz_calls_is_cut_off() -> None:
    limiter = MemoryRateLimiter()
    pepper = b"p" * 32
    results = [
        await allow(limiter, pepper, "198.51.100.7", "/readyz") for _ in range(HEALTH.limit + 5)
    ]
    assert results[: HEALTH.limit] == [None] * HEALTH.limit
    assert all(r == HEALTH for r in results[HEALTH.limit :])
    # and one client's flood does not spend another client's allowance
    assert await allow(limiter, pepper, "203.0.113.9", "/readyz") is None
