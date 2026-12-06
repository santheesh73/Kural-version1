"""Irreversible practice skill (pay bill): needs a user token AND a guardian token, both
bound to the exact values; replays and wrong values are refused; nothing is paid
without both."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from tests.integration.conftest import payments, wait_for
from tests.integration.guardian_helpers import ensure_helper, link_token
from tests.integration.test_slice import _redis_get, _redis_set, _start

pytestmark = pytest.mark.integration


def _pay_until_confirm(client: Any, auth: dict[str, str]) -> str:
    ensure_helper(client)
    run_id = _start(client, auth, "pay my electricity bill")
    ev = wait_for(client, auth, run_id, event="guardian.pending")
    confirm = next(e for e in ev["events"] if e["type"] == "confirm.required")
    assert set(confirm["requires"]) == {"user", "guardian"}
    assert any(e["type"] == "guardian.pending" for e in ev["events"])
    # Guard read-back: last 4 only, never the full number.
    assert "ending in nine zero one two" in confirm["read_back"]["en"]
    assert "123456789012" not in json.dumps(ev["events"])
    return run_id


def _mint(client: Any, run_id: str, kind: str, values: dict[str, str] | None = None) -> str:
    from kural.guard.values import values_hash

    rec = json.loads(asyncio.run(_redis_get(f"kural:run:{run_id}:pending:pay")))
    vh = (
        values_hash("practice_pay_bill", "pay", values)
        if values is not None
        else rec["values_hash"]
    )
    tok: str = client.app.state.kural.minter.mint(
        user_id=rec["user_id"],
        run_id=run_id,
        step_id="pay",
        skill_id=rec["skill_id"],
        skill_version=rec["skill_version"],
        values_hash=vh,
        kind=kind,
    )
    return tok


def test_pay_declined_pays_nothing(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "no"})
    assert r.json()["status"] == "declined"
    assert wait_for(client, auth, run_id)["status"] == "blocked"
    assert payments() == before


def test_pay_user_yes_without_guardian_pays_nothing(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "awaiting_guardian"
    # No guardian approval -> times out (CONFIRM_TIMEOUT_S=20) and stops.
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked", d
    assert payments() == before


def test_pay_guardian_token_for_other_values_rejected(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "awaiting_guardian"
    bad = _mint(client, run_id, "guardian", {"service_number": "987654321098"})
    asyncio.run(_redis_set(f"kural:run:{run_id}:tok:pay:guardian", bad))
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and "token_rejected" in (d["block_reason"] or "")
    assert payments() == before


def test_pay_user_token_cannot_stand_in_for_guardian(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "awaiting_guardian"
    # A second *user*-kind token placed in the guardian slot must not count.
    asyncio.run(_redis_set(f"kural:run:{run_id}:tok:pay:guardian", _mint(client, run_id, "user")))
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked"
    assert payments() == before


def test_pay_succeeds_with_both_then_no_second_payment(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "awaiting_guardian"
    token = link_token(client)
    # The helper sees masked values only.
    v = client.post("/helper/links/view", json={"token": token})
    assert v.status_code == 200, v.text
    assert "••••9012" in v.json()["summary"]["en"] and "123456789012" not in v.text
    r = client.post("/helper/links/decide", json={"token": token, "decision": "approve"})
    assert r.status_code == 200, r.text
    d = wait_for(client, auth, run_id)
    assert d["status"] == "succeeded", d
    assert payments() == before + 1
    types = [e["type"] for e in d["events"]]
    assert "guardian.result" in types
    result = next(e for e in d["events"] if e["type"] == "result.ready")
    assert "1234.50" in result["speak"]["en"]
    # The same link again: single use -> refused; still exactly one payment.
    r2 = client.post("/helper/links/decide", json={"token": token, "decision": "approve"})
    assert r2.status_code == 400
    r3 = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    assert r3.status_code == 409
    assert payments() == before + 1
