"""Guardian (helper) flows against the real API + worker + practice site.

Pairing needs all three proofs; links are signed, single-use, kind-bound and die with
the helper; the helper's secret goes through the one secret endpoint; every helper
action is told to the user; without a helper an irreversible step fails closed."""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.conftest import payments, wait_for
from tests.integration.guardian_helpers import (
    HELPER_PHONE,
    ensure_helper,
    fresh_auth,
    last,
    link_token,
)
from tests.integration.test_guardian_pay import _pay_until_confirm
from tests.integration.test_slice import _start

pytestmark = pytest.mark.integration


def _confirm_yes(client: Any, auth: dict[str, str], run_id: str) -> dict[str, Any]:
    r = client.post(f"/runs/{run_id}/steps/pay/confirm", headers=auth, json={"utterance": "yes"})
    return dict(r.json())


# ------------------------------------------------------------------ pairing


def test_pairing_needs_code_otp_and_users_yes(client) -> None:
    h = fresh_auth(client, "pairing-user")
    phone = "9876500077"
    r = client.post("/guardians/pair", headers=h, json={"helper_contact": phone})
    assert r.status_code == 200, r.text
    gid, code = r.json()["guardian_id"], r.json()["pairing_code"]
    assert "ending" not in str(r.json())  # the user's screen never shows the helper's number
    # Only one helper at a time.
    assert (
        client.post("/guardians/pair", headers=h, json={"helper_contact": "9876500078"}).status_code
        == 409
    )

    # Wrong code / wrong phone: same generic answer.
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    a = client.post("/helper/pair/start", json={"phone": phone, "code": wrong})
    b = client.post("/helper/pair/start", json={"phone": "9876500099", "code": code})
    assert a.status_code == b.status_code == 400 and a.json() == b.json()

    r = client.post("/helper/pair/start", json={"phone": phone, "code": code})
    assert r.status_code == 202
    ticket = r.json()["ticket"]
    otp = last(client, "pair_otp").code
    bad = f"{(int(otp) + 1) % 10**6:06d}"
    assert (
        client.post("/helper/pair/verify", json={"ticket": ticket, "otp": bad}).status_code == 400
    )
    # A malicious push endpoint (SSRF into our network) is refused.
    evil = {"endpoint": "https://169.254.169.254/x", "keys": {"p256dh": "A" * 87, "auth": "A" * 22}}
    assert (
        client.post(
            "/helper/pair/verify", json={"ticket": ticket, "otp": otp, "push": evil}
        ).status_code
        == 400
    )
    r = client.post("/helper/pair/verify", json={"ticket": ticket, "otp": otp})
    assert r.status_code == 200, r.text
    # Ticket is single use.
    assert (
        client.post("/helper/pair/verify", json={"ticket": ticket, "otp": otp}).status_code == 400
    )

    # Not active until the user says yes (by the deterministic matcher).
    g = client.get("/guardians", headers=h).json()
    assert g["status"] == "helper_verified" and "0 0 7 7" in g["say"]["en"]
    assert (
        client.post(f"/guardians/{gid}/confirm", headers=h, json={"utterance": "maybe"}).json()[
            "status"
        ]
        == "ask_again"
    )
    # A mumbled spoken yes is not enough.
    low = {"utterance": "yes", "spoken": True, "confidence": 0.5}
    assert (
        client.post(f"/guardians/{gid}/confirm", headers=h, json=low).json()["status"]
        == "ask_again"
    )
    r = client.post(f"/guardians/{gid}/confirm", headers=h, json={"utterance": "yes"})
    assert r.json()["status"] == "active"
    assert last(client, "paired").summary.en.startswith("You are now pairing-user")
    # Another user can't see or touch it.
    other = fresh_auth(client, "someone-else")
    assert (
        client.post(
            f"/guardians/{gid}/revoke", headers=other, json={"utterance": "yes"}
        ).status_code
        == 404
    )


def test_pairing_code_burns_after_max_attempts(client) -> None:
    h = fresh_auth(client, "brute-user")
    phone = "9876500088"
    code = client.post("/guardians/pair", headers=h, json={"helper_contact": phone}).json()[
        "pairing_code"
    ]
    for i in range(5):
        guess = f"{(int(code) + 1 + i) % 10**6:06d}"
        assert (
            client.post("/helper/pair/start", json={"phone": phone, "code": guess}).status_code
            == 400
        )
    # Even the right code no longer works.
    assert client.post("/helper/pair/start", json={"phone": phone, "code": code}).status_code == 400


def test_pairing_needs_recent_reauth(client, auth) -> None:
    from datetime import timedelta

    st = client.app.state.kural
    old = st.clock
    try:

        class Later:
            def now(self):  # type: ignore[no-untyped-def]
                return old.now() + timedelta(hours=2)

        h = fresh_auth(client, "stale-user")
        st.clock = Later()
        r = client.post("/guardians/pair", headers=h, json={"helper_contact": "9876500055"})
    finally:
        st.clock = old
    # fresh_auth issued the token at real time; two hours later it is no longer "recent".
    assert r.status_code == 401 and r.json()["detail"] == "reauth_required"


# ------------------------------------------------------------------ approval links


def test_no_helper_means_irreversible_step_is_declined(client) -> None:
    h = fresh_auth(client, "lonely-user")
    # The dev seed gives only "dev" a saved number; say it.
    r = client.post(
        "/runs", headers=h, json={"utterance": "pay my bill 123456789012", "lang": "en"}
    )
    body = r.json()
    while body["status"] == "needs_input":
        body = client.post(
            "/runs",
            headers=h,
            json={"utterance": "yes", "lang": "en", "dialog_id": body["dialog_id"]},
        ).json()
    run_id = body["run_id"]
    wait_for(client, h, run_id, event="confirm.required")
    before = payments()
    r = _confirm_yes(client, h, run_id)
    assert r["status"] == "declined" and "haven't added a helper" in r["say"]["en"]
    assert wait_for(client, h, run_id)["status"] == "blocked"
    assert payments() == before


def test_deny_declines_and_user_is_told(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    assert _confirm_yes(client, auth, run_id)["status"] == "awaiting_guardian"
    token = link_token(client)
    r = client.post("/helper/links/decide", json={"token": token, "decision": "deny"})
    assert r.json()["status"] == "denied"
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and payments() == before
    told = [e for e in d["events"] if e["type"] == "guardian.result"]
    assert told and told[0]["decision"] == "denied" and "said no" in told[0]["say"]["en"]
    acts = client.get("/guardians/activity", headers=auth).json()
    assert any(a["run_id"] == run_id and a["status"] == "denied" for a in acts)


def test_links_are_signed_kind_bound_and_die_with_revoke(client, auth) -> None:
    before = payments()
    run_id = _pay_until_confirm(client, auth)
    assert _confirm_yes(client, auth, run_id)["status"] == "awaiting_guardian"
    token = link_token(client)
    # Tampered token, and the approval link used as a secret link: refused.
    body, sig = token.split(".")
    # Change the first signature character to a *different* one: a fixed "A" left the
    # token untouched about one run in 64 (when the signature began with "A").
    flipped = ("B" if sig[0] == "A" else "A") + sig[1:]
    assert (
        client.post(
            "/helper/links/decide", json={"token": body + "." + flipped, "decision": "approve"}
        ).status_code
        == 400
    )
    assert (
        client.post("/helper/links/view", json={"token": token, "kind": "secret"}).status_code
        == 400
    )
    r = client.post(
        f"/runs/{run_id}/steps/pay/secret", headers={"X-Guardian-Link": token}, json={"value": "1"}
    )
    assert r.status_code == 400
    # The user removes the helper (voice revoke): the open link stops working at once.
    gid = client.get("/guardians", headers=auth).json()["id"]
    r = client.post(f"/guardians/{gid}/revoke", headers=auth, json={"utterance": "சரி"})
    assert r.json()["status"] == "revoked"
    assert last(client, "removed").summary.en.startswith("You are no longer")
    assert (
        client.post(
            "/helper/links/decide", json={"token": token, "decision": "approve"}
        ).status_code
        == 400
    )
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and payments() == before


def test_expired_link_is_refused(client, auth) -> None:
    from datetime import timedelta

    run_id = _pay_until_confirm(client, auth)
    assert _confirm_yes(client, auth, run_id)["status"] == "awaiting_guardian"
    token = link_token(client)
    st = client.app.state.kural
    old = st.clock

    class Later:
        def now(self):  # type: ignore[no-untyped-def]
            return old.now() + timedelta(minutes=6)

    st.clock = Later()
    try:
        r = client.post("/helper/links/decide", json={"token": token, "decision": "approve"})
    finally:
        st.clock = old
    assert r.status_code == 400
    client.post(f"/runs/{run_id}/cancel", headers=auth)


# ------------------------------------------------------------------ secret link


def test_helper_types_the_secret_through_the_secret_endpoint(client, auth) -> None:
    ensure_helper(client)
    run_id = _start(client, auth, "submit a meter check request")
    wait_for(client, auth, run_id, event="secret.required")
    r = client.post(f"/runs/{run_id}/steps/enter_pin/secret/helper", headers=auth)
    assert r.json()["status"] == "asked", r.text
    token = link_token(client, "secret")
    v = client.post("/helper/links/view", json={"token": token, "kind": "secret"})
    assert v.status_code == 200 and "PIN" in v.json()["summary"]["en"]
    # The secret link can't approve anything.
    assert (
        client.post(
            "/helper/links/decide", json={"token": token, "decision": "approve"}
        ).status_code
        == 400
    )
    # Bound to this run + step only.
    assert (
        client.post(
            f"/runs/{run_id}/steps/other/secret",
            headers={"X-Guardian-Link": token},
            json={"value": "4821"},
        ).status_code
        == 400
    )
    r = client.post(
        f"/runs/{run_id}/steps/enter_pin/secret",
        headers={"X-Guardian-Link": token},
        json={"value": "4821"},
    )
    assert r.status_code == 204, r.text
    # Single use.
    r = client.post(
        f"/runs/{run_id}/steps/enter_pin/secret",
        headers={"X-Guardian-Link": token},
        json={"value": "4821"},
    )
    assert r.status_code == 400
    d = wait_for(client, auth, run_id, event="confirm.required")
    assert any(
        e["type"] == "progress.say" and "helper typed" in (e.get("say") or {}).get("en", "")
        for e in d["events"]
    )
    assert "4821" not in str(d["events"])
    client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "no"})
    wait_for(client, auth, run_id)


def test_dev_outbox_is_dev_only_and_needs_a_session(client) -> None:
    assert client.get("/dev/guardian/outbox").status_code == 401
    # The helper's number is never in it beyond the last 4.
    h = fresh_auth(client, "dev")
    out = client.get("/dev/guardian/outbox", headers=h).json()
    assert all(HELPER_PHONE not in str(m) for m in out)
