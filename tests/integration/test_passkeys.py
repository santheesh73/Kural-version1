"""Passkeys end to end with Chromium's virtual authenticator (CDP WebAuthn domain):
real navigator.credentials.create/get in a page on the configured RP origin, verified
by the API with py_webauthn. Covers sign-up, login, re-auth, challenge replay and a
key from another account."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest

pytestmark = pytest.mark.integration

ORIGIN = "http://localhost:5173"  # WEBAUTHN_ORIGINS default; rp_id "localhost"
DEVICE = "pk-device-" + "p" * 40

# Minimal base64url <-> ArrayBuffer glue (what the PWA will do in phase 7).
JS = """
window.b2a = (s) => { s = s.replace(/-/g, '+').replace(/_/g, '/'); while (s.length % 4) s += '=';
  return Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer; };
window.a2b = (b) => btoa(String.fromCharCode(...new Uint8Array(b)))
  .replace(/\\+/g, '-').replace(/\\//g, '_').replace(/=+$/, '');
window.create = async (o) => {
  o.challenge = b2a(o.challenge); o.user.id = b2a(o.user.id);
  o.excludeCredentials = (o.excludeCredentials || []).map(c => ({...c, id: b2a(c.id)}));
  const c = await navigator.credentials.create({publicKey: o});
  return {id: c.id, rawId: a2b(c.rawId), type: c.type,
    response: {clientDataJSON: a2b(c.response.clientDataJSON),
               attestationObject: a2b(c.response.attestationObject),
               transports: c.response.getTransports()}};
};
window.get = async (o) => {
  o.challenge = b2a(o.challenge);
  o.allowCredentials = (o.allowCredentials || []).map(c => ({...c, id: b2a(c.id)}));
  const c = await navigator.credentials.get({publicKey: o});
  return {id: c.id, rawId: a2b(c.rawId), type: c.type,
    response: {clientDataJSON: a2b(c.response.clientDataJSON),
               authenticatorData: a2b(c.response.authenticatorData),
               signature: a2b(c.response.signature),
               userHandle: c.response.userHandle ? a2b(c.response.userHandle) : null}};
};
"""


@pytest.fixture
def browser_page() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        exe = os.environ.get("CHROMIUM_PATH") or None
        browser = p.chromium.launch(executable_path=exe)
        page = browser.new_page()
        # A blank page on the RP origin: nothing listens on :5173, Playwright serves it.
        page.route(
            f"{ORIGIN}/**",
            lambda r: r.fulfill(status=200, content_type="text/html", body="<p>kural</p>"),
        )
        page.goto(ORIGIN + "/")
        page.add_script_tag(content=JS)
        yield page
        browser.close()


def _authenticator(page: Any, *, verified: bool = True) -> Any:
    cdp = page.context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    cdp.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": verified,
                "automaticPresenceSimulation": True,
            }
        },
    )
    return cdp


def _sign_up(c: Any, page: Any, name: str) -> dict[str, Any]:
    opts = c.post("/auth/passkey/register/options", json={"display_name": name}).json()
    assert opts["options"]["authenticatorSelection"]["userVerification"] == "required"
    cred = page.evaluate("o => create(o)", opts["options"])
    r = c.post(
        "/auth/passkey/register/verify",
        json={"challenge_id": opts["challenge_id"], "credential": cred, "display_name": name},
        headers={"X-Kural-Device": DEVICE},
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _assert(c: Any, page: Any, path: str = "/auth/passkey/login/options", **kw: Any) -> Any:
    opts = c.post(path, **kw).json()
    return opts["challenge_id"], page.evaluate("o => get(o)", opts["options"])


def test_passkey_signup_login_and_reauth(fresh: Any, browser_page: Any) -> None:
    _authenticator(browser_page)
    signup = _sign_up(fresh, browser_page, "Meena")
    h = {"Authorization": f"Bearer {signup['access_token']}"}
    me = fresh.get("/me", headers=h).json()
    assert me["display_name"] == "Meena" and me["id"] == signup["user_id"]

    # Login with the discoverable credential: no username needed.
    cid, cred = _assert(fresh, browser_page)
    r = fresh.post(
        "/auth/passkey/login/verify",
        json={"challenge_id": cid, "credential": cred},
        headers={"X-Kural-Device": DEVICE},
    )
    assert r.status_code == 200 and r.json()["user_id"] == signup["user_id"]
    # The same assertion again: the challenge was single-use.
    r2 = fresh.post(
        "/auth/passkey/login/verify",
        json={"challenge_id": cid, "credential": cred},
        headers={"X-Kural-Device": DEVICE},
    )
    assert r2.status_code == 401

    # Re-auth (for sensitive changes) with the same key.
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    cid, cred = _assert(fresh, browser_page, "/auth/reauth/options", headers=h)
    r = fresh.post("/auth/reauth/verify", headers=h, json={"challenge_id": cid, "credential": cred})
    assert r.status_code == 200, r.text
    devices = fresh.get(
        "/me/devices", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    ).json()
    assert [d["passkeys"] for d in devices] == [1]


def test_reauth_with_another_users_key_is_refused(fresh: Any, browser_page: Any) -> None:
    import psycopg

    from tests.integration.conftest import ENV

    _authenticator(browser_page)
    a = _sign_up(fresh, browser_page, "Asha")
    b = _sign_up(fresh, browser_page, "Bala")
    with psycopg.connect(ENV["DATABASE_URL"].replace("+asyncpg", "")) as db:
        (asha_key,) = db.execute(
            "SELECT credential_id FROM webauthn_credentials WHERE user_id=%s", (a["user_id"],)
        ).fetchone()
    hb = {"Authorization": f"Bearer {b['access_token']}"}
    # A genuine re-auth challenge for Bala, answered with Asha's key (same phone).
    opts = fresh.post("/auth/reauth/options", headers=hb).json()
    opts["options"]["allowCredentials"] = [{"type": "public-key", "id": asha_key}]
    cred = browser_page.evaluate("o => get(o)", opts["options"])
    r = fresh.post(
        "/auth/reauth/verify",
        headers=hb,
        json={"challenge_id": opts["challenge_id"], "credential": cred},
    )
    assert r.status_code == 401


def test_unverified_user_cannot_register(fresh: Any, browser_page: Any) -> None:
    # Presence without verification (no PIN/biometric) must not create an account.
    _authenticator(browser_page, verified=False)
    opts = fresh.post("/auth/passkey/register/options", json={"display_name": "NoUV"}).json()
    with pytest.raises(Exception, match=r"NotAllowedError|not allowed"):
        browser_page.evaluate("o => create(o)", opts["options"])
