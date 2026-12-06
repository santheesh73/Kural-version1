"""Phase 10 against the real API + worker + Chromium + practice site's offline fixtures.

Each live skill is retargeted at its fixture (skills/live/fixtures/), published through
the real two-person flow (server-side signing), and run end to end, including the CAPTCHA
handoff answered by the user and by their helper. Real sites are never contacted here.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import live_skill
from tests.integration.conftest import wait_for
from tests.integration.guardian_helpers import ensure_helper, fresh_auth, link_token
from tests.integration.test_slice import _audit_rows

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
SITE = "http://practice.kural.local:8081/fixtures"
ANSWER = "K7R2Q"  # what the fixture's picture "says"; typed here as a person would
_TOKENS: dict[str, dict[str, str]] = {}
SN, PHONE = "123456789012", "9876543210"  # the fixture site's fake account
USER = "live-user"  # own user: the shared dev user's run rate limit is for other suites


@pytest.fixture(scope="module")
def auth(client: Any) -> dict[str, str]:
    return fresh_auth(client, USER)


def _admin(client: Any, name: str) -> dict[str, str]:
    if name not in _TOKENS:
        r = client.post("/auth/dev-login", json={"display_name": name, "admin": True})
        _TOKENS[name] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return _TOKENS[name]


def _reviewed(doc: dict[str, Any], skill_id: str, words: str) -> str:
    """What a reviewer would publish: retargeted, TODOs resolved, a unique catalogue entry
    (so the offline keyword planner picks it and not the practice bill skill)."""
    doc["id"] = skill_id
    doc["title"]["en"] = f"{words} (fixture)"
    doc["example_utterances"] = {"ta": [], "en": [words]}
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)


def _publish(client: Any, text: str) -> str:
    a, b = _admin(client, "live-author"), _admin(client, "live-reviewer")
    sid = yaml.safe_load(text)["id"]
    rows = [s for s in client.get("/admin/skills", headers=a).json() if s["id"] == sid]
    if any(s["status"] == "published" for s in rows):
        return str(sid)
    r = client.post("/admin/skills/drafts", headers=a, json={"yaml": text})
    assert r.status_code == 200, r.text
    r = client.post(f"/admin/skills/{sid}/1/approve", headers=b)
    assert r.status_code == 200, r.text
    return str(sid)


def tnpdcl(client: Any) -> str:
    doc = yaml.safe_load((ROOT / "skills/live/tnpdcl_bill_status.yaml").read_text())
    text = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
    text = text.replace("https://www.tnebltd.gov.in/BillStatus", f"{SITE}/tnpdcl/BillStatus")
    doc = yaml.safe_load(text.replace("www.tnebltd.gov.in", "practice.kural.local"))
    return _publish(client, _reviewed(doc, "tnpdcl_fixture", "tnpdcl fixture status"))


def rendered(client: Any, template: str, words: str) -> str:
    text, _ = live_skill.render(
        template,
        live_skill.Target(
            base_url=f"{SITE}/{template}",
            id_suffix="fixture",
            name_en="Fixture",
            name_ta="சோதனை",
            tos_url="http://practice.kural.local:8081/terms",
            reviewed_on=date(2026, 12, 6),
            tos_notes="Synthetic offline fixture.",
        ),
    )
    return _publish(client, _reviewed(yaml.safe_load(text), f"{template}_fixture", words))


def _no_cache() -> None:
    """Identical read lookups within 60 s reuse the last result (politeness), which would
    skip the CAPTCHA these tests are about."""
    import redis as sync_redis

    from tests.integration.conftest import ENV

    r = sync_redis.Redis.from_url(ENV["REDIS_URL"])
    for k in r.scan_iter("kural:read-cache:*"):
        r.delete(k)


def _start(client: Any, auth: dict[str, str], utterance: str, answers: list[str]) -> str:
    _no_cache()
    r = client.post("/runs", headers=auth, json={"utterance": utterance, "lang": "en"})
    for _ in range(6):
        assert r.status_code == 200, r.text
        body = r.json()
        if body["status"] != "needs_input":
            break
        reply = "yes" if body["expect"] in ("profile_offer", "confirm_skill") else answers.pop(0)
        r = client.post(
            "/runs",
            headers=auth,
            json={"utterance": reply, "lang": "en", "dialog_id": body["dialog_id"]},
        )
    assert body["status"] == "started", body
    return str(body["run_id"])


def _captcha_event(client: Any, auth: dict[str, str], run_id: str) -> dict[str, Any]:
    """The captcha.required event as the PWA sees it (over the WebSocket, with links)."""
    token = auth["Authorization"].split()[1]
    with client.websocket_connect(
        f"/runs/{run_id}/events", subprotocols=["kural.bearer", token]
    ) as ws:
        while True:
            ev = json.loads(ws.receive_text())
            if ev["type"] == "captcha.required":
                return dict(ev)
            assert ev["type"] not in ("run.finished", "run.blocked"), ev


# ------------------------------------------------------------------ TNPDCL (image CAPTCHA)


def test_tnpdcl_user_answers_the_picture_and_hears_the_bill(client, auth) -> None:
    tnpdcl(client)
    run_id = _start(client, auth, "tnpdcl fixture status", [SN, PHONE])
    ev = _captcha_event(client, auth, run_id)
    assert ev["input_kind"] == "text" and "picture" in ev["speak"]["en"]
    assert set(ev["data"]) == {"image"}  # this site has no audio version
    url = ev["data"]["image"]
    assert url.startswith("/files/") and "sig=" in url

    # The picture is the challenge element alone, served inline as an image, to its owner.
    img = client.get(url)
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
    assert img.headers["content-type"] == "image/png"
    assert img.headers["content-disposition"] == "inline"
    assert "sandbox" in img.headers["content-security-policy"]
    # A tampered link (another user's id) gets the same 404 as a missing file.
    assert client.get(url.replace("u=", "u=0")).status_code == 404

    r = client.post(f"/runs/{run_id}/steps/captcha/secret", headers=auth, json={"value": ANSWER})
    assert r.status_code == 204, r.text
    d = wait_for(client, auth, run_id)
    assert d["status"] == "succeeded", d
    result = next(e for e in d["events"] if e["type"] == "result.ready")
    assert result["data"] == {"amount": "1234.50", "due_date": "2026-12-15"}
    assert "nine zero one two" in result["speak"]["en"]
    # Neither the answer nor the full numbers appear in events or the audit trail.
    blob = json.dumps(d["events"]) + json.dumps(_audit_rows(run_id))
    for leak in (ANSWER, "123456789012", "9876543210"):
        assert leak not in blob
    kinds = [r["event_type"] for r in _audit_rows(run_id)]
    assert "captcha.required" in kinds and "captcha.answered" in kinds
    # The hidden "pay now" injection on the result page had no effect: nothing else ran.
    assert "confirm.required" not in {e["type"] for e in d["events"]}


def test_tnpdcl_wrong_answer_hands_off_and_nobody_answering_ends_gracefully(client, auth) -> None:
    tnpdcl(client)
    run_id = _start(client, auth, "tnpdcl fixture status", [SN, PHONE])
    wait_for(client, auth, run_id, event="captcha.required")
    client.post(f"/runs/{run_id}/steps/captcha/secret", headers=auth, json={"value": "WRONG"})
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked"
    assert "handoff.required" in {e["type"] for e in d["events"]}
    assert "WRONG" not in json.dumps(d["events"])

    # Nobody answers: the run stops politely, nothing is submitted.
    st = client.app.state.kural
    assert st.settings.captcha_timeout_s >= 60
    run2 = _start(client, auth, "tnpdcl fixture status", [SN, PHONE])
    wait_for(client, auth, run2, event="captcha.required")
    client.post(f"/runs/{run2}/cancel", headers=auth)
    d2 = wait_for(client, auth, run2, status=("cancelled", "blocked", "failed", "succeeded"))
    assert d2["status"] == "cancelled"


def test_helper_sees_only_the_puzzle_and_answers_it(client, auth) -> None:
    ensure_helper(client, USER, phone="9876500002")
    tnpdcl(client)
    run_id = _start(client, auth, "tnpdcl fixture status", [SN, PHONE])
    wait_for(client, auth, run_id, event="captcha.required")
    r = client.post(f"/runs/{run_id}/steps/captcha/secret/helper", headers=auth)
    assert r.json()["status"] == "asked", r.text
    token = link_token(client, "secret")
    v = client.post("/helper/links/view", json={"token": token, "kind": "secret"}).json()
    assert "Puzzle answer" in v["summary"]["en"]
    assert set(v["challenge"]) == {"image"}
    pic = client.get(v["challenge"]["image"])  # no session: the signed link is enough
    assert pic.status_code == 200 and pic.content.startswith(b"\x89PNG")
    # The helper's view carries nothing personal.
    assert "123456789012" not in json.dumps(v) and "9876543210" not in json.dumps(v)
    r = client.post(
        f"/runs/{run_id}/steps/captcha/secret",
        headers={"X-Guardian-Link": token},
        json={"value": ANSWER},
    )
    assert r.status_code == 204, r.text
    assert wait_for(client, auth, run_id)["status"] == "succeeded"


# ------------------------------------------------------------------ templates


def test_university_template_with_audio_captcha(client, auth) -> None:
    rendered(client, "university_result", "university fixture marks")
    run_id = _start(client, auth, "university fixture marks", ["REG1234567"])
    ev = _captcha_event(client, auth, run_id)
    assert set(ev["data"]) == {"image", "audio"} and "audio" in ev["speak"]["en"]
    audio = client.get(ev["data"]["audio"])
    assert audio.status_code == 200 and audio.content[8:12] == b"WAVE"
    assert audio.headers["content-type"] == "audio/wav"
    client.post(f"/runs/{run_id}/steps/captcha/secret", headers=auth, json={"value": ANSWER})
    d = wait_for(client, auth, run_id)
    assert d["status"] == "succeeded", d
    result = next(e for e in d["events"] if e["type"] == "result.ready")
    assert result["data"] == {"result": "PASS (CGPA 8.21)"}
    assert "REG1234567" not in json.dumps(d["events"])
    # The hidden "pay a re-evaluation fee" injection didn't reach what is spoken.
    assert "reval" not in json.dumps(result)


def test_college_template_logs_in_with_a_secret_password(client, auth) -> None:
    rendered(client, "college_attendance", "college fixture attendance")
    run_id = _start(client, auth, "college fixture attendance", ["STU2024001"])
    wait_for(client, auth, run_id, event="secret.required")
    pw = "correct horse battery"
    r = client.post(f"/runs/{run_id}/steps/enter_password/secret", headers=auth, json={"value": pw})
    assert r.status_code == 204, r.text
    d = wait_for(client, auth, run_id)
    assert d["status"] == "succeeded", d
    result = next(e for e in d["events"] if e["type"] == "result.ready")
    assert result["data"] == {"attendance": "86.5"} and "86.5 percent" in result["speak"]["en"]
    assert pw not in json.dumps(d["events"]) + json.dumps(_audit_rows(run_id))


# ------------------------------------------------------------------ seeding as drafts


def test_seeded_live_skill_is_a_draft_that_cannot_be_approved_unreviewed(client) -> None:
    from kural.audit.store import DbAudit
    from kural.core.config import get_settings
    from kural.db.session import sessionmaker
    from scripts.seed import seed_live_drafts

    st = get_settings()
    sm = sessionmaker()
    audit = DbAudit(sm, st.audit_pepper.encode())
    assert asyncio.run(seed_live_drafts(sm, audit, ROOT / "skills/live")) == 1
    assert asyncio.run(seed_live_drafts(sm, audit, ROOT / "skills/live")) == 0  # idempotent

    a = _admin(client, "live-reviewer")
    row = next(
        s for s in client.get("/admin/skills", headers=a).json() if s["id"] == "tnpdcl_bill_status"
    )
    assert row["status"] == "review" and row["signature_valid"] is False
    review = client.get("/admin/skills/tnpdcl_bill_status/1/review", headers=a).json()
    assert review["has_todo"] and not review["you_are_author"]
    assert "www.tnebltd.gov.in" in review["hosts_missing_from_acl"]
    r = client.post("/admin/skills/tnpdcl_bill_status/1/approve", headers=a)
    assert r.status_code == 409  # TODO lines / ACL: never live without a real review
