"""Play the helper in integration tests: the fake notifier's outbox stands in for the
helper's WhatsApp / push notifications."""

from __future__ import annotations

from typing import Any

HELPER_PHONE = "9876500001"


def outbox(client: Any) -> list[Any]:
    return list(client.app.state.kural.notifier.sent)


def last(client: Any, kind: str) -> Any:
    msgs = [m for _, m in outbox(client) if m.kind == kind]
    assert msgs, f"no {kind} message sent"
    return msgs[-1]


def link_token(client: Any, kind: str = "approval") -> str:
    link = last(client, kind).link
    assert "#t=" in link and "?" not in link  # token only in the fragment
    return str(link.split("#t=", 1)[1])


def fresh_auth(client: Any, name: str) -> dict[str, str]:
    """A new dev login (fresh auth time, so re-auth-gated calls pass)."""
    tok = client.post("/auth/dev-login", json={"display_name": name}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/me/consent", headers=h, json={"version": "v1"}).status_code == 200
    return h


def ensure_helper(client: Any, name: str = "dev", phone: str = HELPER_PHONE) -> str:
    """Pair an active helper for `name` through the real three-step flow (idempotent)."""
    h = fresh_auth(client, name)
    g = client.get("/guardians", headers=h).json()
    if g and g["status"] == "active":
        return str(g["id"])
    if g:
        client.post(f"/guardians/{g['id']}/revoke", headers=h, json={"utterance": "yes"})
    r = client.post("/guardians/pair", headers=h, json={"helper_contact": phone})
    assert r.status_code == 200, r.text
    gid, code = r.json()["guardian_id"], r.json()["pairing_code"]
    r = client.post("/helper/pair/start", json={"phone": phone, "code": code})
    assert r.status_code == 202, r.text
    otp = last(client, "pair_otp").code
    r = client.post("/helper/pair/verify", json={"ticket": r.json()["ticket"], "otp": otp})
    assert r.status_code == 200, r.text
    r = client.post(f"/guardians/{gid}/confirm", headers=h, json={"utterance": "ஆம்"})
    assert r.json()["status"] == "active", r.text
    return str(gid)
