"""Phase 4: sessions (rotation, reuse detection, CSRF, device binding), OTP limits,
re-auth, devices, profile (last4), consent, erasure, run cancel, admin CRUD."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from tests.integration.conftest import ENV, submissions, wait_for
from tests.integration.test_slice import _submit_until_confirm

pytestmark = pytest.mark.integration

DEVICE_A = "devA-" + "a" * 40
DEVICE_B = "devB-" + "b" * 40
_phones = iter(range(9000000000, 9000099999, 7))


def _db() -> psycopg.Connection[Any]:
    return psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", ""), autocommit=True)


def _bearer(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def _dev(c: Any, name: str, admin: bool = False) -> dict[str, str]:
    r = c.post("/auth/dev-login", json={"display_name": name, "admin": admin})
    assert r.status_code == 200, r.text
    return _bearer(r.json()["access_token"])


def _otp_user(c: Any, name: str) -> str:
    """A user with an OTP phone registered (via a dev session). Returns the phone."""
    phone = str(next(_phones))
    r = c.put("/me/otp-phone", headers=_dev(c, name), json={"phone": phone})
    assert r.status_code == 202, r.text
    return phone


def _code(c: Any, phone: str) -> str:
    sent: dict[str, str] = c.app.state.kural.otp_sender.sent
    return sent["+91" + phone]


def _otp_login(c: Any, phone: str, device: str = DEVICE_A) -> dict[str, Any]:
    assert c.post("/auth/otp/request", json={"phone": phone}).status_code == 202
    r = c.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": _code(c, phone), "device_label": "phone"},
        headers={"X-Kural-Device": device},
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _jar(c: Any, name: str) -> str | None:
    vals = [ck.value for ck in c.cookies.jar if ck.name == name]
    return vals[-1] if vals else None


def _restore(c: Any, rt: str, csrf: str) -> None:
    """Put a (possibly old) refresh token back in the jar, as a thief replaying it."""
    c.cookies.clear()
    c.cookies.set("kural_rt", rt, domain="testserver.local", path="/auth")
    c.cookies.set("kural_csrf", csrf, domain="testserver.local", path="/")


def _refresh(c: Any, device: str = DEVICE_A, csrf: str | None = "cookie") -> Any:
    h = {"X-Kural-Device": device}
    if csrf == "cookie":
        h["X-CSRF-Token"] = _jar(c, "kural_csrf") or ""
    elif csrf:
        h["X-CSRF-Token"] = csrf
    return c.post("/auth/refresh", headers=h)


# ------------------------------------------------------------------ sessions


def test_refresh_rotates_and_reuse_revokes_family(fresh: Any) -> None:
    phone = _otp_user(fresh, "rot")
    login = _otp_login(fresh, phone)
    assert fresh.get("/me", headers=_bearer(login["access_token"])).status_code == 200
    old_rt = _jar(fresh, "kural_rt")
    assert old_rt and _jar(fresh, "kural_csrf") == login["csrf_token"]

    # No CSRF header -> refused (a cross-site request can send cookies, not headers).
    assert _refresh(fresh, csrf=None).status_code == 401
    # The 401 cleared the cookies; put them back for the real attempt.
    _restore(fresh, old_rt, login["csrf_token"])

    r = _refresh(fresh)
    assert r.status_code == 200, r.text
    new_access = r.json()["access_token"]
    assert _jar(fresh, "kural_rt") not in (None, old_rt)
    assert fresh.get("/me", headers=_bearer(new_access)).status_code == 200

    # Replay the rotated token (as a thief would): the whole family dies at once.
    _restore(fresh, old_rt, login["csrf_token"])
    assert _refresh(fresh).status_code == 401
    assert fresh.get("/me", headers=_bearer(new_access)).status_code == 401


def test_refresh_from_another_device_is_refused(fresh: Any) -> None:
    phone = _otp_user(fresh, "devbind")
    login = _otp_login(fresh, phone, DEVICE_A)
    assert _refresh(fresh, device=DEVICE_B).status_code == 401
    # Treated as theft: the original session is revoked too.
    assert fresh.get("/me", headers=_bearer(login["access_token"])).status_code == 401


def test_logout_revokes_access_token(fresh: Any) -> None:
    login = _otp_login(fresh, _otp_user(fresh, "logout"))
    h = _bearer(login["access_token"])
    assert fresh.post("/auth/logout", headers=h).status_code == 204
    assert fresh.get("/me", headers=h).status_code == 401
    assert _refresh(fresh).status_code == 401


# ------------------------------------------------------------------ OTP


def test_otp_wrong_codes_lock_out(fresh: Any) -> None:
    phone = _otp_user(fresh, "otplock")
    assert fresh.post("/auth/otp/request", json={"phone": phone}).status_code == 202
    real = _code(fresh, phone)
    wrong = "000000" if real != "000000" else "111111"
    codes = [
        fresh.post(
            "/auth/otp/verify",
            json={"phone": phone, "code": wrong},
            headers={"X-Kural-Device": DEVICE_A},
        ).status_code
        for _ in range(5)
    ]
    assert codes == [401, 401, 401, 401, 429]
    # Locked: even the right code (and a new code) is refused for now.
    r = fresh.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": real},
        headers={"X-Kural-Device": DEVICE_A},
    )
    assert r.status_code == 429
    assert fresh.post("/auth/otp/request", json={"phone": phone}).status_code == 429


def test_otp_request_limit_and_no_account_oracle(fresh: Any) -> None:
    phone = _otp_user(fresh, "otpreq")
    assert [
        fresh.post("/auth/otp/request", json={"phone": phone}).status_code for _ in range(4)
    ] == [
        202,
        202,
        202,
        429,
    ]
    unknown = str(next(_phones))
    r = fresh.post("/auth/otp/request", json={"phone": unknown})
    # Same answer for a number with no account, and nothing is sent to it.
    assert r.status_code == 202 and r.json()["say"]["en"].startswith("If this number")
    assert "+91" + unknown not in fresh.app.state.kural.otp_sender.sent
    r = fresh.post(
        "/auth/otp/verify",
        json={"phone": unknown, "code": "123456"},
        headers={"X-Kural-Device": DEVICE_A},
    )
    assert r.status_code == 401


def test_otp_code_is_single_use(fresh: Any) -> None:
    phone = _otp_user(fresh, "otponce")
    _otp_login(fresh, phone)
    code = _code(fresh, phone)
    r = fresh.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": code},
        headers={"X-Kural-Device": DEVICE_A},
    )
    assert r.status_code == 401


# ------------------------------------------------------------------ re-auth, profile


def _stale(c: Any, login: dict[str, Any]) -> dict[str, str]:
    """Same session, but the last passkey/OTP check was 10 minutes ago."""
    from kural.auth.jwt import decode, issue

    secret = c.app.state.kural.settings.jwt_secret
    claims = decode(secret, login["access_token"])
    tok = issue(
        secret,
        str(claims["sub"]),
        900,
        sid=str(claims["sid"]),
        auth_at=datetime.now(UTC) - timedelta(minutes=10),
    )
    return _bearer(tok)


def test_sensitive_changes_need_recent_reauth(fresh: Any) -> None:
    phone = _otp_user(fresh, "reauth")
    login = _otp_login(fresh, phone)
    stale = _stale(fresh, login)
    r = fresh.put("/me/profile/phone", headers=stale, json={"value": "9876543210"})
    assert r.status_code == 401 and r.json()["detail"] == "reauth_required"
    assert fresh.post("/me/delete", headers=stale, json={"confirm": True}).status_code == 401
    # Reading and withdrawing are never gated.
    assert fresh.get("/me/profile", headers=stale).status_code == 200
    assert fresh.post("/me/consent/withdraw", headers=stale).status_code == 200

    assert fresh.post("/auth/otp/request", json={"phone": phone}).status_code == 202
    r = fresh.post(
        "/auth/reauth/otp", headers=stale, json={"phone": phone, "code": _code(fresh, phone)}
    )
    assert r.status_code == 200, r.text
    again = _bearer(r.json()["access_token"])
    r = fresh.put("/me/profile/phone", headers=again, json={"value": "9876543210"})
    assert r.status_code == 200 and r.json()["last4"] == "3210"
    # The refreshed session keeps the new auth time.
    assert _refresh(fresh).status_code == 200


def test_profile_returns_last4_only(fresh: Any) -> None:
    login = _otp_login(fresh, _otp_user(fresh, "prof"))
    h = _bearer(login["access_token"])
    r = fresh.put("/me/profile/consumer_number", headers=h, json={"value": "123456789012"})
    assert r.status_code == 200 and "123456789012" not in r.text
    got = fresh.get("/me/profile", headers=h).json()
    assert got == [
        {"field": "consumer_number", "last4": "9012", "updated_at": got[0]["updated_at"]}
    ]
    with _db() as db:
        (ct,) = db.execute(
            "SELECT ciphertext FROM profiles WHERE field_name='consumer_number' AND user_id=%s",
            (login["user_id"],),
        ).fetchone()
    assert "123456789012" not in ct
    assert fresh.put("/me/profile/Bad-Name", headers=h, json={"value": "x"}).status_code == 422
    assert fresh.delete("/me/profile/consumer_number", headers=h).status_code == 204
    assert fresh.get("/me/profile", headers=h).json() == []


# ------------------------------------------------------------------ devices


def test_devices_list_and_revoke(fresh: Any) -> None:
    phone = _otp_user(fresh, "devices")
    a = _otp_login(fresh, phone, DEVICE_A)
    a_rt = _jar(fresh, "kural_rt") or ""
    b = _otp_login(fresh, phone, DEVICE_B)
    ha, hb = _bearer(a["access_token"]), _bearer(b["access_token"])
    devs = fresh.get("/me/devices", headers=ha).json()
    assert len(devs) == 2 and sum(d["current"] for d in devs) == 1
    other = next(d for d in devs if not d["current"])

    assert fresh.post(f"/me/devices/{other['id']}/revoke", headers=ha).status_code == 204
    assert fresh.get("/me", headers=hb).status_code == 401  # lost phone signed out at once
    assert _refresh(fresh, device=DEVICE_B).status_code == 401
    assert [d["id"] for d in fresh.get("/me/devices", headers=ha).json()] != [other["id"]]
    # Device A is unaffected.
    _restore(fresh, a_rt, a["csrf_token"])
    assert _refresh(fresh, device=DEVICE_A).status_code == 200
    # Someone else's device id: same 404 as a missing one.
    intruder = _dev(fresh, "intruder")
    assert fresh.post(f"/me/devices/{devs[0]['id']}/revoke", headers=intruder).status_code == 404


# ------------------------------------------------------------------ consent


def test_runs_need_current_consent(fresh: Any) -> None:
    h = _dev(fresh, "noconsent")
    r = fresh.post("/runs", headers=h, json={"utterance": "what is my electricity bill"})
    assert r.json()["status"] == "consent_required" and r.json()["say"]["ta"]
    assert fresh.post("/me/consent", headers=h, json={"version": "v0"}).status_code == 409
    r = fresh.post("/me/consent", headers=h, json={"version": "v1", "channel": "voice"})
    assert r.status_code == 200 and r.json()["granted"] is True
    assert fresh.get("/me", headers=h).json()["consent_granted"] is True
    assert fresh.post("/me/consent/withdraw", headers=h).json()["accepted"] is True
    assert fresh.get("/me/consent", headers=h).json()["granted"] is False
    r = fresh.post("/runs", headers=h, json={"utterance": "what is my electricity bill"})
    assert r.json()["status"] == "consent_required"


# ------------------------------------------------------------------ erasure


def test_delete_account_erases_and_tombstones(fresh: Any) -> None:
    phone = _otp_user(fresh, "erase-me")
    login = _otp_login(fresh, phone)
    h = _bearer(login["access_token"])
    fresh.put("/me/profile/consumer_number", headers=h, json={"value": "123456789012"})
    fresh.post("/me/consent", headers=h, json={"version": "v1"})
    # v2: a linked WhatsApp number with message metadata must go too.
    wa = f"erase-{uuid.uuid4().hex[:10]}"
    assert fresh.post("/dev/channels/whatsapp/link", headers=h, json={"ref": wa}).status_code == 204
    fresh.post("/dev/channels/whatsapp/message", json={"ref": wa, "text": "hello"})
    assert fresh.post("/me/delete", headers=h, json={}).status_code == 422  # explicit only
    r = fresh.post("/me/delete", headers=h, json={"confirm": True})
    assert r.status_code == 202, r.text
    job = r.json()["job_id"]
    # Signed out everywhere immediately.
    assert fresh.get("/me", headers=h).status_code == 401
    assert _refresh(fresh).status_code == 401

    uid = login["user_id"]
    deadline = time.time() + 30
    with _db() as db:
        while time.time() < deadline:
            (status,) = db.execute(
                "SELECT status FROM deletion_jobs WHERE id=%s", (job,)
            ).fetchone()
            if status == "done":
                break
            time.sleep(0.3)
        assert status == "done"
        name, deleted, phash = db.execute(
            "SELECT display_name, deleted_at, login_phone_hash FROM users WHERE id=%s", (uid,)
        ).fetchone()
        assert name == "deleted" and deleted is not None and phash is None
        for table in (
            "profiles",
            "sessions",
            "devices",
            "consents",
            "webauthn_credentials",
            "channel_identities",
            "channel_messages",
            "phone_pins",
            "usage_quotas",
        ):
            (n,) = db.execute(f"SELECT count(*) FROM {table} WHERE user_id=%s", (uid,)).fetchone()
            assert n == 0, table
    # The WhatsApp number no longer reaches the account.
    sent = fresh.post("/dev/channels/whatsapp/message", json={"ref": wa, "text": "hi"}).json()
    assert "isn't linked" in sent["sent"][0]["text"]
    # The phone can no longer sign in.
    assert fresh.post("/auth/otp/request", json={"phone": phone}).status_code == 202
    assert "+91" + phone in fresh.app.state.kural.otp_sender.sent  # old code from login
    r = fresh.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": _code(fresh, phone)},
        headers={"X-Kural-Device": DEVICE_A},
    )
    assert r.status_code == 401


# ------------------------------------------------------------------ cancel


def test_cancel_while_awaiting_confirmation(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    run_id = _submit_until_confirm(client, auth)
    r = client.post(f"/runs/{run_id}/cancel", headers=auth)
    assert r.status_code == 200 and r.json()["cancelled"] is True
    # Too late to say yes now.
    r = client.post(f"/runs/{run_id}/steps/submit/confirm", headers=auth, json={"utterance": "ஆம்"})
    assert r.status_code == 409
    d = wait_for(client, auth, run_id, status=("cancelled",))
    assert any(e["type"] == "run.cancelled" for e in d["events"])
    assert submissions() == before
    # Idempotent once finished.
    assert client.post(f"/runs/{run_id}/cancel", headers=auth).json()["status"] == "cancelled"


def test_cancel_queued_run_and_other_users_run(client: Any, auth: dict[str, str]) -> None:
    uid = client.get("/me", headers=auth).json()["id"]
    run_id = str(uuid.uuid4())
    with _db() as db:  # a run the worker has not picked up yet
        db.execute(
            "INSERT INTO runs (id, user_id, skill_id, status, lang, created_at)"
            " VALUES (%s, %s, 'practice_bill_status', 'queued', 'en', now())",
            (run_id, uid),
        )
    other = _dev(client, "mallory2")
    assert client.post(f"/runs/{run_id}/cancel", headers=other).status_code == 404
    r = client.post(f"/runs/{run_id}/cancel", headers=auth)
    assert r.json()["status"] == "cancelled"
    d = client.get(f"/runs/{run_id}", headers=auth).json()
    assert d["status"] == "cancelled" and d["events"][-1]["type"] == "run.cancelled"


# ------------------------------------------------------------------ admin


def test_admin_crud(client: Any) -> None:
    from kural.auth.jwt import issue

    user = _dev(client, "plain-user")
    assert client.get("/admin/users", headers=user).status_code == 403
    admin = _dev(client, "admin")
    admin_id = client.get("/me", headers=admin).json()["id"]

    users = client.get("/admin/users", headers=admin).json()
    assert {"plain-user", "admin"} <= {u["display_name"] for u in users}
    assert client.get("/admin/runs?limit=5", headers=admin).status_code == 200
    audit = client.get("/admin/audit?limit=5", headers=admin).json()
    assert len(audit) == 5 and audit[0]["seq"] > audit[-1]["seq"]
    assert client.get("/admin/deletion-jobs", headers=admin).status_code == 200

    target = next(u["id"] for u in users if u["display_name"] == "plain-user")
    assert (
        client.patch(
            f"/admin/users/{admin_id}", headers=admin, json={"is_admin": False}
        ).status_code
        == 409
    )
    r = client.patch(f"/admin/users/{target}", headers=admin, json={"is_admin": True})
    assert r.status_code == 200 and r.json()["is_admin"] is True
    client.patch(f"/admin/users/{target}", headers=admin, json={"is_admin": False})

    # Kill switch on a throwaway skill row.
    with _db() as db:
        db.execute(
            "INSERT INTO skills (id, version, yaml, signature, status)"
            " VALUES ('zz_admin_test', 1, 'id: x', 'sig', 'published') ON CONFLICT DO NOTHING"
        )
    detail = client.get("/admin/skills/zz_admin_test/1", headers=admin).json()
    assert detail["signature_valid"] is False and detail["status"] == "published"
    r = client.post("/admin/skills/zz_admin_test/1/retire", headers=admin)
    assert r.json()["status"] == "retired"
    assert client.post("/admin/skills/nope/1/retire", headers=admin).status_code == 404

    # Changes need a recent re-auth even for admins.
    secret = client.app.state.kural.settings.jwt_secret
    stale = _bearer(
        issue(
            secret,
            admin_id,
            900,
            admin=True,
            auth_at=datetime.now(UTC) - timedelta(minutes=30),
        )
    )
    assert client.get("/admin/users", headers=stale).status_code == 200
    r = client.post("/admin/skills/zz_admin_test/1/retire", headers=stale)
    assert r.status_code == 401 and r.json()["detail"] == "reauth_required"
