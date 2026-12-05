"""Phase 2: confirmation honours STT confidence + silence; per-IP rate limits."""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.conftest import submissions, wait_for
from tests.integration.test_slice import _submit_until_confirm

pytestmark = pytest.mark.integration


def _confirm(client: Any, auth: dict[str, str], run_id: str, **body: Any) -> dict[str, Any]:
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def test_low_confidence_yes_never_mints(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    run_id = _submit_until_confirm(client, auth)
    r = _confirm(client, auth, run_id, utterance="ஆம்", confidence=0.4)
    assert r["status"] == "ask_again" and r["confirmed"] is False
    # A clear, confident yes afterwards still works (ask-again is not a dead end).
    r = _confirm(client, auth, run_id, utterance="ஆம்", confidence=0.93)
    assert r["status"] == "token_issued"
    d = wait_for(client, auth, run_id, timeout=60)
    assert d["status"] == "succeeded" and submissions() == before + 1


def test_repeated_silence_declines_and_submits_nothing(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    run_id = _submit_until_confirm(client, auth)
    r = _confirm(client, auth, run_id, silence=True)
    assert r["status"] == "ask_again" and "hear" in r["say"]["en"]
    r = _confirm(client, auth, run_id, utterance="", confidence=0.9)
    assert r["status"] == "declined" and r["say"]["en"].startswith("I didn't get a clear yes")
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and submissions() == before


def test_per_ip_auth_limit_returns_429(stack: Any) -> None:
    from fastapi.testclient import TestClient

    from kural.api.app import create_app
    from kural.core.config import get_settings

    app = create_app(get_settings())
    with TestClient(app, client=("198.51.100.77", 50000)) as c:
        codes = [
            c.post("/auth/dev-login", json={"display_name": "rl"}).status_code for _ in range(21)
        ]
        assert codes[:20].count(429) == 0 and codes[20] == 429
        r = c.post("/auth/dev-login", json={"display_name": "rl"})
        assert r.status_code == 429 and r.headers["retry-after"] == "60"
        assert r.json()["say"]["ta"]
        # Health checks are never limited.
        assert c.get("/healthz").status_code == 200
