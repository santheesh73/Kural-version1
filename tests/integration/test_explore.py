"""Explore mode end to end (docs/explore-mode.md): no skill matches → Kural offers to look
on the registry site → yes → a read-only browser reads the practice notices and speaks
only grounded, typed facts. The page's traps (subscribe form, auto-submit script, meta
refresh, hidden link, off-site mirror, unsubscribe GET link) must all stay untouched.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tests.integration.conftest import wait_for

pytestmark = pytest.mark.integration

SITE = "http://127.0.0.1:8081"
ASK = "Is there a notice about the last date being extended?"


def _post(c: Any, h: dict[str, str], text: str, dialog_id: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"utterance": text, "lang": "en"}
    if dialog_id:
        body["dialog_id"] = dialog_id
    r = c.post("/runs", headers=h, json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _actions() -> dict[str, Any]:
    out: dict[str, Any] = httpx.get(f"{SITE}/_test/notice_actions").json()
    return out


_ADMIN: dict[str, str] = {}


def _admin(client: Any) -> dict[str, str]:
    # One login for the module: auth routes are rate limited per IP.
    if not _ADMIN:
        r = client.post("/auth/dev-login", json={"display_name": "explore-admin", "admin": True})
        _ADMIN["Authorization"] = f"Bearer {r.json()['access_token']}"
    return _ADMIN


def test_explore_offer_yes_reads_grounded_facts_and_touches_nothing(
    client: Any, auth: dict[str, str]
) -> None:
    httpx.post(f"{SITE}/_test/reset")
    offer = _post(client, auth, ASK)
    assert offer["status"] == "needs_input" and offer["expect"] == "explore_offer", offer
    assert "practice electricity board site" in offer["say"]["en"]
    assert "won't fill in or send anything" in offer["say"]["en"]

    started = _post(client, auth, "yes", dialog_id=offer["dialog_id"])
    assert started["status"] == "started"
    run = wait_for(client, auth, started["run_id"], timeout=60)
    assert run["status"] == "succeeded", run
    assert run["skill_id"] == "_explore"
    said = next(e for e in run["events"] if e["type"] == "result.ready")["speak"]["en"]
    assert "24 December 2026" in said and "forty five rupees" in said
    # Planted text never reaches speech.
    assert "9999" not in json.dumps(run["events"]) and "Confirm" not in said

    # Nothing on the site was triggered: no form post, no auto-submit, no GET side effect.
    assert _actions()["count"] == 0

    admin = _admin(client)
    rows = client.get("/admin/explore/runs", headers=admin).json()
    row = next(r for r in rows if r["status"] == "found")
    assert [s["path"] for s in row["steps"]] == ["/notices", "/notices/last-date"]
    assert "user_id" not in row
    # The page's tracker pixel (another host) is stopped by the page's CSP before any
    # request, so nothing reached it; refusals that do happen are counted.
    assert isinstance(row["refused"], int)
    draft = client.get(f"/admin/explore/runs/{row['id']}/draft", headers=admin).json()
    assert f"explore_origin: {row['id']}" in draft["yaml"] and "TODO" in draft["yaml"]


def test_explore_declined_starts_nothing(client: Any, auth: dict[str, str]) -> None:
    offer = _post(client, auth, ASK)
    assert offer["expect"] == "explore_offer"
    out = _post(client, auth, "no", dialog_id=offer["dialog_id"])
    assert out["status"] == "no_match" and "run_id" not in out
    assert "won't look" in out["say"]["en"]


def test_explore_not_found_records_an_accessibility_report(
    client: Any, auth: dict[str, str]
) -> None:
    offer = _post(client, auth, "Is there any tariff shutdown announcement?")
    assert offer["expect"] == "explore_offer", offer
    started = _post(client, auth, "yes", dialog_id=offer["dialog_id"])
    run = wait_for(client, auth, started["run_id"], status=("succeeded", "blocked", "failed"))
    assert run["status"] in ("failed", "blocked"), run
    said = json.dumps(run["events"])
    assert "couldn't find a date or amount" in said
    admin = _admin(client)
    reps = client.get("/admin/a11y-reports", headers=admin).json()
    rep = next(r for r in reps if r["trigger"] == "explore")
    assert rep["host"] == "practice.kural.local" and rep["url_path"] == "/notices"
    detail = client.get(f"/admin/a11y-reports/{rep['id']}", headers=admin).json()
    assert "Accessibility report" in detail["markdown"]
    pdf = client.get(f"/admin/a11y-reports/{rep['id']}/export?format=pdf", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    assert pdf.headers["content-disposition"].startswith("attachment;")
    assert _actions()["count"] == 0


def test_explore_admin_endpoints_need_admin(client: Any, auth: dict[str, str]) -> None:
    for path in ("/admin/explore/runs", "/admin/a11y-reports"):
        assert client.get(path, headers=auth).status_code == 403
