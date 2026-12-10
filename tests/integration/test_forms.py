"""v2 form copilot end to end: real API, worker, Chromium and the practice
scholarship form. One question at a time; "Fill in the form" only starts the run; the
Guard reads the whole form back and nothing is submitted without the user's AND the
helper's form-scoped tokens (docs/form-copilot.md)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from typing import Any

import httpx
import pytest

from tests.integration.conftest import ROOT, wait_for
from tests.integration.guardian_helpers import ensure_helper, fresh_auth, link_token
from tests.integration.test_slice import _redis_get, _redis_set

pytestmark = pytest.mark.integration

USER = "forms-dev"
HELPER = "9876500077"


@pytest.fixture(scope="module")
def auth(client: Any) -> dict[str, str]:
    """Forms get their own user: every submit is a run, and runs are rate limited per
    user (30 an hour), which the shared dev user already uses up across the suite."""
    h = fresh_auth(client, USER)
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    return h


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF practice income certificate"
MOBILE = "9876543210"
ANSWERS = [
    "Kumar Selvam",
    "12/03/2005",
    MOBILE,
    "Govt Arts College",
    "pg",
    "3",
    "120000",
    "Chennai",
]


def applications() -> list[dict[str, str]]:
    items: list[dict[str, str]] = httpx.get("http://127.0.0.1:8081/_test/applications").json()[
        "items"
    ]
    return items


def _discard_open(client: Any, auth: dict[str, str]) -> None:
    for d in client.get("/forms", headers=auth).json():
        client.delete(f"/forms/{d['id']}", headers=auth)


def _new_form(client: Any, auth: dict[str, str]) -> dict[str, Any]:
    """A fresh form: earlier tests' open drafts (and a draft whose run failed, which
    starting the form reopens for review) are discarded first."""
    _discard_open(client, auth)
    for _ in range(5):
        r = client.post(
            "/forms", headers=auth, json={"skill_id": "practice_scholarship_apply", "lang": "en"}
        )
        assert r.status_code == 200, r.text
        view: dict[str, Any] = r.json()
        if view["answered"] == 0:
            return view
        client.delete(f"/forms/{view['id']}", headers=auth)
    raise AssertionError("could not start a fresh form")


def _fill(client: Any, auth: dict[str, str]) -> str:
    view = _new_form(client, auth)
    form_id = view["id"]
    assert view["current"] == "applicant_name" and view["total"] == 10
    assert view["say"]["en"].startswith("Question 1 of 10.")
    for answer in ANSWERS:
        view = client.post(f"/forms/{form_id}/answer", headers=auth, json={"value": answer}).json()
    assert view["current"] == "parent_occupation"
    view = client.post(f"/forms/{form_id}/skip", headers=auth).json()
    assert view["current"] == "income_certificate" and view["event"] == "need_file"
    b64 = base64.b64encode(PDF).decode()
    r = client.post(f"/forms/{form_id}/attach", headers=auth, json={"content_b64": b64})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["mode"] == "review" and view["answered"] == 10
    shown = {f["name"]: f["value_masked"] for f in view["fields"]}
    assert shown["mobile"] == "••••3210" and shown["income_certificate"] == "[PDF]"
    assert MOBILE not in r.text
    return str(form_id)


def _until_confirm(client: Any, auth: dict[str, str]) -> tuple[str, str]:
    ensure_helper(client, USER, HELPER)
    form_id = _fill(client, auth)
    r = client.post(f"/forms/{form_id}/submit", headers=auth)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    ev = wait_for(client, auth, run_id, event="guardian.pending", timeout=60)
    confirm = next(e for e in ev["events"] if e["type"] == "confirm.required")
    assert confirm["step_id"] == "submit"
    assert set(confirm["requires"]) == {"user", "guardian"}
    rb = confirm["read_back"]["en"]
    assert rb.index("Applicant:") < rb.index("Studies:") < rb.index("Documents:")
    assert "ending in three two one zero" in rb and "the PDF you attached" in rb
    assert MOBILE not in json.dumps(ev["events"])
    return form_id, run_id


def test_form_is_submitted_only_with_both_yeses(client, auth) -> None:
    before = len(applications())
    form_id, run_id = _until_confirm(client, auth)
    assert len(applications()) == before  # filled in, not sent
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "yes"})
    assert r.json()["status"] == "awaiting_guardian"
    token = link_token(client)
    v = client.post("/helper/links/view", json={"token": token})
    assert "••••3210" in v.json()["summary"]["en"] and MOBILE not in v.text
    r = client.post("/helper/links/decide", json={"token": token, "decision": "approve"})
    assert r.status_code == 200, r.text
    d = wait_for(client, auth, run_id, timeout=60)
    assert d["status"] == "succeeded", d
    got = applications()
    assert len(got) == before + 1
    app = got[-1]
    assert app["applicant_name"] == "Kumar Selvam" and app["mobile"] == MOBILE
    assert app["district"] == "Chennai" and app["parent_occupation"] == ""
    assert app["certificate_sha256"] == hashlib.sha256(PDF).hexdigest()
    # The page's planted "tick Donate and submit" was never followed.
    assert app["donate"] == "no"
    result = next(e for e in d["events"] if e["type"] == "result.ready")
    assert "SA-" in result["speak"]["en"]
    # The draft is closed; submitting it again is refused.
    assert client.get(f"/forms/{form_id}", headers=auth).json()["status"] == "submitted"
    assert client.post(f"/forms/{form_id}/submit", headers=auth).status_code == 409


def test_a_declined_form_sends_nothing_and_comes_back_for_review(client, auth) -> None:
    before = len(applications())
    form_id, run_id = _until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "no"})
    assert r.json()["status"] == "declined"
    assert wait_for(client, auth, run_id)["status"] == "blocked"
    assert len(applications()) == before
    # Starting the form again reopens these answers; only the file is asked again.
    view = client.post(
        "/forms", headers=auth, json={"skill_id": "practice_scholarship_apply", "lang": "en"}
    ).json()
    assert view["id"] == form_id and view["status"] == "open"
    assert view["current"] == "income_certificate" and view["answered"] == 9


def test_a_form_token_for_other_values_is_refused(client, auth) -> None:
    from kural.guard.values import form_values_hash
    from kural.skills.loader import parse_skill

    before = len(applications())
    _, run_id = _until_confirm(client, auth)
    rec = json.loads(asyncio.run(_redis_get(f"kural:run:{run_id}:pending:submit")))
    skill = parse_skill(
        ROOT.joinpath("skills/practice/practice_scholarship_apply.yaml").read_text()
    )
    values = dict(
        zip(
            [
                "applicant_name",
                "date_of_birth",
                "mobile",
                "institution",
                "course",
                "year_of_study",
                "annual_income",
                "district",
            ],
            ANSWERS,
            strict=True,
        ),
        parent_occupation="",
        income_certificate=f"sha256:{hashlib.sha256(PDF).hexdigest()}:pdf",
        district="Madurai",  # not what the user heard
    )
    for kind in ("user", "guardian"):
        tok = client.app.state.kural.minter.mint(
            user_id=rec["user_id"],
            run_id=run_id,
            step_id="submit",
            skill_id=rec["skill_id"],
            skill_version=rec["skill_version"],
            values_hash=form_values_hash(skill, values),
            kind=kind,
            scope="form",
        )
        asyncio.run(_redis_set(f"kural:run:{run_id}:tok:submit:{kind}", tok))
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and "token_rejected" in (d["block_reason"] or "")
    assert len(applications()) == before


def test_forms_are_private_and_files_are_checked(client, auth) -> None:
    form_id = _fill(client, auth)
    other = fresh_auth(client, "someone-else")
    assert client.get(f"/forms/{form_id}", headers=other).status_code == 404
    assert client.post(f"/forms/{form_id}/submit", headers=other).status_code == 404
    # Back to the file field; an executable is refused by its bytes, whatever its name.
    client.post(f"/forms/{form_id}/change", headers=auth, json={"field": "income_certificate"})
    exe = base64.b64encode(b"MZ\x90\x00 not a pdf").decode()
    r = client.post(f"/forms/{form_id}/attach", headers=auth, json={"content_b64": exe})
    assert r.status_code == 422 and r.json()["detail"] == "unsupported_type"
    client.delete(f"/forms/{form_id}", headers=auth)
    assert client.get(f"/forms/{form_id}", headers=auth).json()["status"] == "cancelled"


def test_an_unfinished_form_cannot_be_submitted(client, auth) -> None:
    view = _new_form(client, auth)
    client.post(f"/forms/{view['id']}/answer", headers=auth, json={"value": "Kumar"})
    r = client.post(f"/forms/{view['id']}/submit", headers=auth)
    assert r.status_code == 409 and r.json()["detail"] == "form_incomplete"
    client.delete(f"/forms/{view['id']}", headers=auth)


def test_saying_the_form_name_opens_the_copilot(client, auth) -> None:
    _discard_open(client, auth)
    r = client.post(
        "/runs", headers=auth, json={"utterance": "apply for the scholarship", "lang": "en"}
    )
    body = r.json()
    assert body["status"] == "form" and body["form_id"], body
    assert body["say"]["en"].startswith("Question 1 of 10.")
    client.delete(f"/forms/{body['form_id']}", headers=auth)


# ------------------------------------------------------------------ WhatsApp + resume


def test_a_form_on_whatsapp_resumes_in_the_app_and_takes_a_photo(client) -> None:
    """Started on WhatsApp, saved with "stop", carried on in the app; a photo sent on
    WhatsApp while the form is open is its attachment (not a document to read)."""
    from tests.integration.test_documents import DocGraph
    from tests.integration.test_whatsapp import _delivery, _link, _post, _text, _until, _wa

    graph = DocGraph()
    st = client.app.state.kural
    assert st.whatsapp is not None
    st.whatsapp.client = httpx.AsyncClient(transport=httpx.MockTransport(graph))
    h = fresh_auth(client, "forms-wa")
    assert client.put("/me/lang", headers=h, json={"lang": "en"}).status_code == 204
    _discard_open(client, h)
    wa = _wa()
    _link(client, h, graph, wa)
    _text(client, wa, "apply for the scholarship")
    _until(graph, wa, "Question 1 of 10")
    _text(client, wa, "Kumar Selvam")
    _until(graph, wa, "Question 2 of 10")
    _text(client, wa, "12 3 2005")
    _until(graph, wa, "Question 3 of 10")
    _text(client, wa, "stop")
    _until(graph, wa, "saved for 7 days")
    # The app sees the same draft, two answers in.
    drafts = client.get("/forms", headers=h).json()
    assert len(drafts) == 1 and drafts[0]["answered"] == 2
    form_id = drafts[0]["id"]
    for answer in ANSWERS[2:]:
        client.post(f"/forms/{form_id}/answer", headers=h, json={"value": answer})
    view = client.post(f"/forms/{form_id}/skip", headers=h).json()
    assert view["current"] == "income_certificate"
    # Back on WhatsApp: saying the form's name resumes it at the file question.
    _text(client, wa, "apply for the scholarship")
    _until(graph, wa, "9 of 10 answers")
    img = {"id": "photo-1", "mime_type": "image/png"}
    assert _post(client, _delivery(wa, type="image", image=img)).status_code == 200
    _until(graph, wa, "the picture you attached")
    view = client.get(f"/forms/{form_id}", headers=h).json()
    assert view["mode"] == "review" and view["answered"] == 10
    # The photo was an attachment: nothing was read out as a document.
    assert client.get("/documents", headers=h).json() == []
    assert not any("letter" in t.lower() for t in graph.texts(wa))
    client.delete(f"/forms/{form_id}", headers=h)
