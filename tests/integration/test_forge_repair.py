"""Phase 9 against the real API + worker + practice site: two-person publishing with
server-side signing, Skill Forge recordings → drafts, and the repair loop (drift → masked
evidence → proposal → fresh-context re-check → reviewed draft → publish → runs again)."""

from __future__ import annotations

import time
from typing import Any

import pytest

from tests.integration.conftest import wait_for
from tests.integration.test_slice import _start

pytestmark = pytest.mark.integration

SKILL = "practice_bill_status"


_TOKENS: dict[str, dict[str, str]] = {}


def _admin(client: Any, name: str) -> dict[str, str]:
    # One login per admin for the whole module: auth routes are rate limited per IP and
    # the shared test client is one IP. Dev tokens carry a fresh auth time (re-auth ok).
    if name not in _TOKENS:
        r = client.post("/auth/dev-login", json={"display_name": name, "admin": True})
        _TOKENS[name] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return _TOKENS[name]


def _latest(client: Any, h: dict[str, str], skill_id: str) -> dict[str, Any]:
    rows = [s for s in client.get("/admin/skills", headers=h).json() if s["id"] == skill_id]
    return max(rows, key=lambda s: s["version"])


def _base(client: Any, h: dict[str, str], skill_id: str) -> tuple[str, int]:
    """YAML of the latest *published* version, renumbered as the next version overall."""
    rows = [s for s in client.get("/admin/skills", headers=h).json() if s["id"] == skill_id]
    pub = max((s for s in rows if s["status"] == "published"), key=lambda s: s["version"])
    nxt = max(s["version"] for s in rows) + 1
    return _bump(_yaml(client, h, skill_id, pub["version"]), pub["version"], nxt), nxt


def _yaml(client: Any, h: dict[str, str], skill_id: str, version: int) -> str:
    return str(client.get(f"/admin/skills/{skill_id}/{version}", headers=h).json()["yaml"])


def _bump(text: str, old: int, new: int) -> str:
    assert f"\nversion: {old}\n" in text
    return text.replace(f"\nversion: {old}\n", f"\nversion: {new}\n", 1)


# ------------------------------------------------------------------ publishing


def test_two_person_publish_signs_server_side(client, auth) -> None:
    a1, a2 = _admin(client, "author-admin"), _admin(client, "reviewer-admin")
    # A plain user (the shared dev user) can't touch drafts.
    assert client.post("/admin/skills/drafts", headers=auth, json={"yaml": "x"}).status_code == 403
    draft, n = _base(client, a1, "practice_submit_request")
    v = n - 1

    # Wrong version and invalid YAML are refused; nothing is stored.
    stale = _bump(draft, n, v)
    assert client.post("/admin/skills/drafts", headers=a1, json={"yaml": stale}).status_code == 409
    bad = draft.replace("action: fill", "action: hack", 1)
    assert client.post("/admin/skills/drafts", headers=a1, json={"yaml": bad}).status_code == 422

    r = client.post("/admin/skills/drafts", headers=a1, json={"yaml": draft})
    assert r.status_code == 200, r.text
    review = client.get(f"/admin/skills/practice_submit_request/{v + 1}/review", headers=a1).json()
    assert review["you_are_author"] and review["status"] == "review"
    # K-06: the admin review carries the same risk summary the Forge shows.
    assert review["risk"]["risk_changes"] == [] and review["risk"]["needs_attention"] is False
    assert f"-version: {v}" in review["diff"] and f"+version: {v + 1}" in review["diff"]
    # Unsigned drafts never run: the executor only loads "published".
    assert _latest(client, a1, "practice_submit_request")["signature_valid"] is False

    # The author can't approve their own skill.
    r = client.post(f"/admin/skills/practice_submit_request/{v + 1}/approve", headers=a1)
    assert r.status_code == 409 and "different admin" in r.json()["detail"]
    r = client.post(f"/admin/skills/practice_submit_request/{v + 1}/approve", headers=a2)
    assert r.status_code == 200, r.text
    latest = _latest(client, a2, "practice_submit_request")
    assert latest["status"] == "published" and latest["signature_valid"] is True
    health = {h["id"]: h for h in client.get("/admin/health/skills", headers=a2).json()}
    assert health["practice_submit_request"]["loads"] is True
    # Approving twice is refused (single transition).
    assert (
        client.post(
            f"/admin/skills/practice_submit_request/{v + 1}/approve", headers=a2
        ).status_code
        == 409
    )
    # Retire it again so other tests keep running the original version.
    client.post(f"/admin/skills/practice_submit_request/{v + 1}/retire", headers=a2)


def test_review_shows_a_changed_helper_rule_as_needing_attention(client) -> None:
    """K-06: a draft that changes who must approve a write is flagged on the review."""
    a1 = _admin(client, "author-admin")
    base, n = _base(client, a1, "practice_submit_request")
    assert "risk: write," in base
    changed = base.replace("risk: write,", "risk: write, guardian_required: true,", 1)
    assert (
        client.post("/admin/skills/drafts", headers=a1, json={"yaml": changed}).status_code == 200
    )
    r = client.get(f"/admin/skills/practice_submit_request/{n}/review", headers=a1).json()["risk"]
    assert r["helper_added"] == ["submit"] and r["needs_attention"] is True
    client.post(
        f"/admin/skills/practice_submit_request/{n}/retire",
        headers=_admin(client, "reviewer-admin"),
    )


def test_publish_refuses_todo_and_hosts_outside_the_acl(client) -> None:
    a1, a2 = _admin(client, "author-admin"), _admin(client, "reviewer-admin")
    base, n = _base(client, a1, SKILL)
    v = n - 1
    foreign = base.replace("practice.kural.local", "elsewhere.example")
    assert (
        client.post("/admin/skills/drafts", headers=a1, json={"yaml": foreign}).status_code == 200
    )
    rv = client.get(f"/admin/skills/{SKILL}/{v + 1}/review", headers=a2).json()
    assert rv["hosts_missing_from_acl"] == ["elsewhere.example"]
    acl = client.get("/admin/acl", headers=a2).json()
    assert "elsewhere.example" in acl["missing"]
    r = client.post(f"/admin/skills/{SKILL}/{v + 1}/approve", headers=a2)
    assert r.status_code == 409 and "ACL" in r.json()["detail"]
    assert client.post(f"/admin/skills/{SKILL}/{v + 1}/reject", headers=a2).json()["status"] == (
        "rejected"
    )


# ------------------------------------------------------------------ Skill Forge


def test_forge_recording_to_draft_never_carries_values(client) -> None:
    a1 = _admin(client, "author-admin")
    steps = [
        {"action": "fill", "locator": {"label": "Service number"}, "value_template": "{sn}"},
        {"action": "click", "locator": {"role": "button", "name": "Check bill"}},
        {"action": "extract", "locator": {"role": "status", "name": "Amount due"}},
    ]
    start = "http://practice.kural.local:8081/bill"
    # A literal typed value, a CSS selector or an extra navigation is refused outright.
    leaky = [{**steps[0], "value_template": "123456789012"}, *steps[1:]]
    assert (
        client.post(
            "/admin/forge/recordings", headers=a1, json={"start_url": start, "steps": leaky}
        ).status_code
        == 409
    )
    css = [{"action": "click", "locator": {"text": "#submit"}}]
    assert (
        client.post(
            "/admin/forge/recordings", headers=a1, json={"start_url": start, "steps": css}
        ).status_code
        == 422
    )
    r = client.post(
        "/admin/forge/recordings", headers=a1, json={"start_url": start, "steps": steps}
    )
    assert r.status_code == 200, r.text
    rec_id = r.json()["id"]
    r = client.post(
        f"/admin/forge/recordings/{rec_id}/compile",
        headers=a1,
        json={"skill_id": "practice_forge_demo", "title_en": "Bill amount (forge demo)"},
    )
    text = r.json()["yaml"]
    assert "{sn}" in text and "TODO:" in text and "risk: write" in text
    d = client.post("/admin/skills/drafts", headers=a1, json={"yaml": text})
    assert d.status_code == 200, d.text
    a2 = _admin(client, "reviewer-admin")
    r = client.post("/admin/skills/practice_forge_demo/1/approve", headers=a2)
    assert r.status_code == 409 and "TODO" in r.json()["detail"]


# ------------------------------------------------------------------ repair loop


def _wait_item(client: Any, h: dict[str, str], item_id: str, statuses: set[str]) -> dict[str, Any]:
    deadline = time.time() + 90
    while time.time() < deadline:
        it: dict[str, Any] = client.get(f"/admin/repair-queue/{item_id}", headers=h).json()
        if it["status"] in statuses:
            return it
        time.sleep(0.5)
    raise TimeoutError(it)


def test_drift_is_repaired_rechecked_reviewed_and_runs_again(client, auth) -> None:
    a1, a2 = _admin(client, "author-admin"), _admin(client, "reviewer-admin")
    base, n = _base(client, a1, SKILL)
    v = n - 1
    # The site "renamed" its button: publish a version whose locator no longer matches.
    broken = base.replace('name: "Check bill"}', 'name: "Check my bill"}')
    assert "Check my bill" in broken
    assert client.post("/admin/skills/drafts", headers=a1, json={"yaml": broken}).status_code == 200
    assert client.post(f"/admin/skills/{SKILL}/{v + 1}/approve", headers=a2).status_code == 200
    try:
        run_id = _start(client, auth, "my bill")
        assert wait_for(client, auth, run_id, timeout=60)["status"] == "failed"

        items = [
            i
            for i in client.get("/admin/repair-queue", headers=a1).json()
            if i["skill_id"] == SKILL and i["skill_version"] == v + 1
        ]
        assert items, "drift was not queued"
        item = client.get(f"/admin/repair-queue/{items[0]['id']}", headers=a1).json()
        assert item["old_locator"] == {"role": "button", "name": "Check my bill"}
        snap = item["evidence"]["snapshot"]
        # Masked at capture: the field's value and the typed number are gone.
        assert 'button "Check bill"' in snap and "[value]" in snap
        assert "9012" not in snap and item["evidence"]["url_path"] == "/bill"

        # A proposal is a validated locator only, then re-checked by the worker.
        r = client.post(f"/admin/repair-queue/{item['id']}/propose", headers=a1)
        assert r.json()["new_locator"] == {"role": "button", "name": "Check bill"}, r.text
        # Not accepted before the re-check has passed.
        assert (
            client.post(f"/admin/repair-queue/{item['id']}/accept", headers=a1).status_code == 409
        )
        checked = _wait_item(client, a1, item["id"], {"verified", "check_failed"})
        assert checked["status"] == "verified", checked
        assert checked["evidence"]["check"]["outcome"] == "succeeded"

        r = client.post(f"/admin/repair-queue/{item['id']}/accept", headers=a1)
        assert r.status_code == 200, r.text
        draft = r.json()["draft"]
        assert draft["version"] == v + 2
        # Still two people: the admin who accepted the repair can't publish it alone.
        assert client.post(f"/admin/skills/{SKILL}/{v + 2}/approve", headers=a1).status_code == 409
        diff = client.get(f"/admin/skills/{SKILL}/{v + 2}/review", headers=a2).json()["diff"]
        assert "Check bill" in diff
        assert client.post(f"/admin/skills/{SKILL}/{v + 2}/approve", headers=a2).status_code == 200

        run_id = _start(client, auth, "my bill")
        assert wait_for(client, auth, run_id, timeout=60)["status"] == "succeeded"
    finally:
        for ver in (v + 1, v + 2):
            client.post(f"/admin/skills/{SKILL}/{ver}/retire", headers=a2)


def test_solo_review_override_is_off_by_default_and_audited(client) -> None:
    import psycopg

    from tests.integration.conftest import ENV

    a1 = _admin(client, "author-admin")
    draft, n = _base(client, a1, "practice_submit_request")
    assert client.post("/admin/skills/drafts", headers=a1, json={"yaml": draft}).status_code == 200
    st = client.app.state.kural
    # Off by default: the author alone is refused.
    r = client.post(f"/admin/skills/practice_submit_request/{n}/approve", headers=a1)
    assert r.status_code == 409
    st.settings.allow_solo_review = True
    try:
        r = client.post(f"/admin/skills/practice_submit_request/{n}/approve", headers=a1)
        assert r.status_code == 200, r.text
    finally:
        st.settings.allow_solo_review = False
        client.post(f"/admin/skills/practice_submit_request/{n}/retire", headers=a1)
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as c:
        rows = c.execute(
            "SELECT count(*) FROM audit_log WHERE event_type = 'skill.solo_review'"
        ).fetchone()
    assert rows and rows[0] >= 1


def test_recorder_captures_semantic_steps_and_never_the_typed_value(stack) -> None:
    import asyncio
    import json
    import os

    from scripts.forge_record import record

    typed = "123456789012"  # a number the practice site knows

    async def walk(page: Any) -> None:
        await page.get_by_label("Service number", exact=True).fill(typed)
        await page.get_by_role("button", name="Check bill").click()
        await page.get_by_role("status", name="Amount due").click(modifiers=["Alt"])

    rec = asyncio.run(
        record(
            "http://practice.kural.local:8081/bill",
            headless=True,
            chromium_path=os.environ.get("CHROMIUM_PATH") or None,
            host_rules="MAP practice.kural.local 127.0.0.1",
            script=walk,
        )
    )
    assert typed not in json.dumps(rec)
    assert [(s["action"], s["locator"]) for s in rec["steps"]] == [
        ("fill", {"label": "Service number"}),
        ("click", {"role": "button", "name": "Check bill"}),
        ("extract", {"role": "status", "name": "Amount due"}),
    ]
    assert rec["steps"][0]["value_template"] == "{service_number}"
