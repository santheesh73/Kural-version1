"""Phase 1 foundation: metrics, consent lifecycle, v1 events and receipts."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from tests.integration.conftest import wait_for
from tests.integration.test_slice import _submit_until_confirm

pytestmark = pytest.mark.integration


def test_metrics_use_route_templates_not_ids(client: Any, auth: dict[str, str]) -> None:
    rid = str(uuid.uuid4())
    client.get(f"/runs/{rid}", headers=auth)
    body = client.get("/metrics").text
    assert "kural_http_requests_total" in body
    # The concrete id must never become a label (cardinality + privacy).
    assert rid not in body
    assert 'route="/runs/{run_id}"' in body


def test_blocked_run_speaks_on_failure_and_receipt_v1(client: Any, auth: dict[str, str]) -> None:
    run_id = _submit_until_confirm(client, auth)
    d = client.get(f"/runs/{run_id}", headers=auth).json()
    ev = next(e for e in d["events"] if e["type"] == "confirm.required")
    assert ev["expires_at"], "confirm.required must carry expires_at"
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "no"})
    assert r.json()["status"] == "declined"
    d = wait_for(client, auth, run_id)
    blocked = [e for e in d["events"] if e["type"] == "run.blocked"]
    # Spoken text is the skill's plain on_failure line, never the internal reason.
    assert blocked and blocked[-1]["speak"]["en"].startswith("Sorry")
    receipts = client.get("/receipts", headers=auth).json()
    rec = next(x for x in receipts if x["run_id"] == run_id)
    assert rec["skill_version"] == 1 and rec["expires_at"] and rec["repaired"] is False


def test_consent_grant_withdraw_and_deletion_job(stack: Any) -> None:
    from kural.consent import service
    from kural.db.models import User
    from kural.db.session import sessionmaker

    async def go() -> None:
        sm = sessionmaker()
        async with sm() as s, s.begin():
            u = User(display_name="consent-test")
            s.add(u)
            await s.flush()
            assert not await service.has_current(s, u.id)
            await service.grant(s, u.id, "test")
            await s.flush()
            assert await service.has_current(s, u.id)
            job = await service.request_deletion(s, u.id)
            assert job.status == "queued"
            assert not await service.has_current(s, u.id)

    asyncio.run(go())
