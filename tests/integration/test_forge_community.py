"""v2 Phase 8: the Forge community workflow end to end (docs/forge-community.md).

Submit → personal-data scan → sandbox run on the submission's own fixtures (real
browser, no network) → review by someone else → signing by a maintainer (not the
author, naming every new host, after a fresh passkey check) → published. Plus pulls,
reports, translation review and role checks.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from kural.forge.pii import verhoeff_digit
from tests.integration.conftest import ROOT
from tests.integration.test_api_v4 import _otp_login, _otp_user

pytestmark = pytest.mark.integration

CHECKS = {
    "tos_read": True,
    "official_domain": True,
    "no_personal_data": True,
    "read_back_clear": True,
    "tamil_checked": True,
    "sandbox_checked": True,
}
SN = "123456789012"  # the practice site's documented fake service number


def _login(c: Any, name: str, admin: bool = False) -> tuple[dict[str, str], str]:
    r = c.post("/auth/dev-login", json={"display_name": name, "admin": admin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["user_id"]


@pytest.fixture(scope="module")
def team(client: Any) -> dict[str, dict[str, str]]:
    """author (contributor), rev + rev2 (reviewers, Malayalam), maint (maintainer).
    Logged in once for the module: sign-in routes are rate limited per address."""
    return _team(client)


def _team(c: Any) -> dict[str, dict[str, str]]:
    admin, _ = _login(c, "forge-admin", admin=True)
    out: dict[str, dict[str, str]] = {"admin": admin}
    for name, roles, langs in (
        ("author", ["contributor"], []),
        ("rev", ["reviewer"], ["ml"]),
        ("rev2", ["reviewer"], ["ml"]),
        ("maint", ["maintainer"], []),
    ):
        h, uid = _login(c, f"forge-{name}")
        r = c.put(
            f"/forge/members/{uid}",
            headers=admin,
            json={"handle": f"nss_{name}", "roles": roles, "languages": langs},
        )
        assert r.status_code == 204, r.text
        out[name] = h
    return out


def _practice_pages() -> list[dict[str, str]]:
    from practice_site.app import app

    site = TestClient(app)
    return [
        {"method": "GET", "path": "/bill", "html": site.get("/bill").text},
        {
            "method": "POST",
            "path": "/bill",
            "html": site.post("/bill", data={"service_number": SN}).text,
        },
    ]


def _yaml(skill_id: str) -> str:
    text = (ROOT / "skills/practice/practice_bill_status.yaml").read_text()
    return text.replace("id: practice_bill_status", f"id: {skill_id}", 1)


def _submit(c: Any, h: dict[str, str], skill_id: str, **extra: Any) -> dict[str, Any]:
    body = {
        "yaml": _yaml(skill_id),
        "fixtures": _practice_pages(),
        "test_inputs": {"slots": {"service_number": SN}},
        "note": "Recorded at the NSS camp",
        "minutes": 90,
        **extra,
    }
    r = c.post("/forge/submissions", headers=h, json=body)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _until_tested(c: Any, h: dict[str, str], sub_id: str, timeout: float = 120) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        v: dict[str, Any] = c.get(f"/forge/submissions/{sub_id}", headers=h).json()
        if v["status"] != "testing":
            return v
        time.sleep(0.5)
    raise TimeoutError(sub_id)


def _new_id() -> str:
    return f"community_bill_{uuid.uuid4().hex[:6]}"


def test_a_submission_is_tested_reviewed_by_someone_else_and_signed(client, team) -> None:
    t = team
    sid = _new_id()
    sub = _submit(client, t["author"], sid)
    assert sub["status"] == "testing" and sub["pii_findings"] == []
    assert sub["risk"]["hosts_added"] == ["practice.kural.local"]
    view = _until_tested(client, t["rev"], sub["id"])
    assert view["status"] == "in_review", view["test_report"]
    report = view["test_report"]
    assert report["passed"] and report["control"]["outcome"] == "succeeded"
    assert report["control"]["extracted"] == {"amount": "1234.50", "due_date": "2026-12-15"}
    # The page's tracker never got a request out: the sandbox has no network.
    assert "tracker.evil.example" in report["control"]["blocked_hosts"]
    assert report["drift_total"] == 9
    # Fixtures come back as plain text, never rendered.
    fx = client.get(f"/forge/submissions/{sub['id']}/fixtures/0", headers=t["rev"])
    assert fx.headers["content-type"].startswith("text/plain")
    assert fx.headers["content-security-policy"] == "sandbox"

    # Nobody signs before an approving review by someone other than the author.
    url = f"/forge/submissions/{sub['id']}"
    hosts = {"approve_hosts": ["practice.kural.local"]}
    r = client.post(f"{url}/sign", headers=t["maint"], json=hosts)
    assert r.status_code == 409 and "approving review" in r.json()["detail"]
    # The author can't review their own work; a contributor can't review at all.
    r = client.post(f"{url}/reviews", headers=t["author"], json={"verdict": "approve"})
    assert r.status_code == 403
    # Approving needs every checklist item.
    r = client.post(f"{url}/reviews", headers=t["rev"], json={"verdict": "approve"})
    assert r.status_code == 422
    r = client.post(
        f"{url}/reviews",
        headers=t["rev"],
        json={"verdict": "approve", "checklist": CHECKS, "minutes_confirmed": 60},
    )
    assert r.status_code == 200, r.text
    # A reviewer can't sign; the author can't sign (even as an admin would need step-up).
    assert client.post(f"{url}/sign", headers=t["rev"], json=hosts).status_code == 403
    assert client.post(f"{url}/sign", headers=t["author"], json=hosts).status_code == 403
    # The maintainer must name every new host, exactly.
    r = client.post(f"{url}/sign", headers=t["maint"], json={"approve_hosts": []})
    assert r.status_code == 422 and "practice.kural.local" in r.json()["detail"]
    r = client.post(f"{url}/sign", headers=t["maint"], json=hosts)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "published"
    skills = {s["id"]: s for s in client.get("/admin/skills", headers=t["admin"]).json()}
    assert skills[sid]["status"] == "published" and skills[sid]["signature_valid"] is True
    # Signing twice is refused.
    assert client.post(f"{url}/sign", headers=t["maint"], json=hosts).status_code == 409

    # Reputation and hours: only reviewer-confirmed time counts as confirmed.
    me = client.get("/forge/me", headers=t["author"]).json()
    assert me["handle"] == "nss_author" and me["reputation"]["accepted"] >= 1
    csv = client.get("/forge/me/hours.csv", headers=t["author"]).text
    assert f"nss_author,{time.strftime('%Y')}" in csv and f"{sid},1,published,1.5,1.0" in csv

    # Emergency pull: one maintainer, at once.
    r = client.post(f"/forge/skills/{sid}/pull", headers=t["maint"], json={"reason": "unsafe"})
    assert r.status_code == 200 and r.json()["retired_versions"] == 1
    skills = {s["id"]: s for s in client.get("/admin/skills", headers=t["admin"]).json()}
    assert skills[sid]["status"] == "retired"


def test_personal_data_blocks_review_and_signing(client, team) -> None:
    t = team
    base = "23456789012"
    aadhaar = base + verhoeff_digit(base)
    pages = _practice_pages()
    pages[1]["html"] = pages[1]["html"].replace(
        "</body>", f"<p>Aadhaar {aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:]}</p></body>"
    )
    sub = _submit(client, t["author"], _new_id(), fixtures=pages)
    assert sub["status"] == "pii_found"
    finding = sub["pii_findings"][0]
    assert finding["kind"] == "aadhaar" and finding["last4"] == aadhaar[-4:]
    assert aadhaar not in str(sub)  # only the last 4 is ever kept in the finding
    url = f"/forge/submissions/{sub['id']}"
    r = client.post(
        f"{url}/reviews", headers=t["rev"], json={"verdict": "approve", "checklist": CHECKS}
    )
    assert r.status_code == 409
    r = client.post(
        f"{url}/sign", headers=t["maint"], json={"approve_hosts": ["practice.kural.local"]}
    )
    assert r.status_code == 409
    # The author withdraws it; the unsigned draft is closed.
    assert client.post(f"{url}/withdraw", headers=t["author"]).status_code == 204


def test_a_forge_draft_cannot_be_signed_around_the_forge(client, fresh, team) -> None:
    t = team
    sid = _new_id()
    sub = _submit(client, t["author"], sid)
    r = client.post(f"/admin/skills/{sid}/1/approve", headers=t["admin"])
    assert r.status_code == 409 and "Forge submission" in r.json()["detail"]
    # Contributors see only their own submissions; another's is not found.
    other, oid = _login(fresh, "forge-other")
    client.put(
        f"/forge/members/{oid}",
        headers=t["admin"],
        json={"handle": "nss_other", "roles": ["contributor"]},
    )
    assert client.get(f"/forge/submissions/{sub['id']}", headers=other).status_code == 404
    assert all(s["id"] != sub["id"] for s in client.get("/forge/submissions", headers=other).json())
    # Someone else's open submission for the same skill blocks a competing one.
    r = client.post(
        "/forge/submissions",
        headers=other,
        json={"yaml": _yaml(sid), "fixtures": _practice_pages()},
    )
    assert r.status_code == 409
    # Non-members can't submit at all.
    nobody, _ = _login(fresh, "forge-nobody")
    assert client.post("/forge/submissions", headers=nobody, json={"yaml": "x"}).status_code in (
        403,
        422,
    )
    assert client.get("/forge/submissions", headers=nobody).status_code == 403
    # Let its sandbox run finish (nothing should be left running at teardown).
    assert _until_tested(client, t["author"], sub["id"])["status"] == "in_review"


def test_signing_needs_a_fresh_passkey_check(client, fresh, team) -> None:
    """A real session (OTP sign-in) is recent enough for other changes, but signing
    needs a passkey step-up on that session: an OTP alone is refused."""
    t = team
    phone = _otp_user(fresh, "forge-otp-maint")
    _, uid = _login(fresh, "forge-otp-maint")
    client.put(
        f"/forge/members/{uid}",
        headers=t["admin"],
        json={"handle": "nss_otp_maint", "roles": ["maintainer"]},
    )
    tok = _otp_login(fresh, phone)["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.get("/forge/reports", headers=h).status_code == 200  # a maintainer
    r = client.post(
        f"/forge/submissions/{uuid.uuid4()}/sign", headers=h, json={"approve_hosts": []}
    )
    assert r.status_code == 401 and r.json()["detail"] == "stepup_required"
    # The admin path to signing needs the same step-up.
    r = client.post("/admin/skills/practice_bill_status/99/approve", headers=h)
    assert r.status_code in (401, 403)


def test_reports_reach_maintainers_with_a_fixed_reason_only(client, fresh, team) -> None:
    t = team
    user, _ = _login(fresh, "forge-report-user")
    r = client.post(
        "/skills/practice_bill_status/report", headers=user, json={"reason": "wrong_answer"}
    )
    assert r.status_code == 202, r.text
    # Free text is refused: it could carry personal data.
    r = client.post(
        "/skills/practice_bill_status/report",
        headers=user,
        json={"reason": "other", "note": "my number is 9876543211"},
    )
    assert r.status_code == 422
    assert (
        client.post(
            "/skills/no_such_skill/report", headers=user, json={"reason": "broken"}
        ).status_code
        == 404
    )
    assert client.get("/forge/reports", headers=t["rev"]).status_code == 403
    reps = client.get("/forge/reports", headers=t["maint"]).json()
    mine = next(
        x for x in reps if x["skill_id"] == "practice_bill_status" and x["status"] == "open"
    )
    r = client.post(
        f"/forge/reports/{mine['id']}/resolve", headers=t["maint"], json={"resolution": "dismissed"}
    )
    assert r.status_code == 204


def test_translations_need_two_native_reviewers_no_self_approval(client, team) -> None:
    t = team
    rows = client.get("/forge/translations/ml", headers=t["rev"]).json()
    entry = next(e for e in rows if e["entry"] == "message:confirm.ask_yes_no")
    assert entry["critical"] and entry["needed"] == 2
    cand = entry["candidates"][0]
    # A reviewer without Malayalam can't review it.
    maint_lang = client.post(
        "/forge/translations/ml/reviews",
        headers=t["maint"],
        json={"entry": entry["entry"], "text_sha": cand["text_sha"], "verdict": "approve"},
    )
    assert maint_lang.status_code == 403
    for who in ("rev", "rev2"):
        r = client.post(
            "/forge/translations/ml/reviews",
            headers=t[who],
            json={"entry": entry["entry"], "text_sha": cand["text_sha"], "verdict": "approve"},
        )
        assert r.status_code == 204, r.text
    out = client.get("/forge/translations/ml/export", headers=t["maint"]).json()
    rec = out["messages"]["confirm.ask_yes_no"]
    assert rec["status"] == "reviewed" and sorted(rec["review"]["by"]) == ["nss_rev", "nss_rev2"]
    # Untouched entries stay pending: nothing is marked reviewed by default.
    assert out["confirm_words"]["status"] == "pending_review"
    # A suggestion can't be approved by the one who made it.
    other = next(e for e in rows if e["entry"] == "message:confirm.gave_up")
    r = client.post(
        "/forge/translations/ml/reviews",
        headers=t["rev"],
        json={
            "entry": other["entry"],
            "text_sha": other["candidates"][0]["text_sha"],
            "verdict": "suggest",
            "text": "തിരുത്തിയ വാചകം",
        },
    )
    assert r.status_code == 204
    rows = client.get("/forge/translations/ml", headers=t["rev"]).json()
    sugg = next(
        c
        for e in rows
        if e["entry"] == "message:confirm.gave_up"
        for c in e["candidates"]
        if c["suggested"]
    )
    r = client.post(
        "/forge/translations/ml/reviews",
        headers=t["rev"],
        json={"entry": other["entry"], "text_sha": sugg["text_sha"], "verdict": "approve"},
    )
    assert r.status_code == 403
    # The catalogue on disk is unchanged: only a reviewed export, applied and committed,
    # changes what users hear.
    from kural.core.languages import is_available

    assert not is_available("ml")
