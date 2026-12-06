"""Guardian delivery: Web Push encryption (checked by an independent decryptor), VAPID,
SSRF guard on push endpoints, WhatsApp template calls, routing and link kinds."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta

import http_ece
import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kural.contracts.common import Bilingual
from kural.core.errors import PolicyError
from kural.crypto.keyring import KeyRing
from kural.guardian.links import sign_link, verify_link
from kural.guardian.notify import (
    Contact,
    FakeNotifier,
    Message,
    RoutingNotifier,
    WebPushNotifier,
    WhatsAppNotifier,
)
from kural.guardian.webpush import (
    PushError,
    Subscription,
    b64u,
    check_endpoint,
    encrypt,
    vapid_header,
    vapid_private_key,
)
from scripts.gen_keys import _ed, _vapid

SUMMARY = Bilingual(ta="கட்டணம். ••••9012", en="Pay electricity bill. service number: ••••9012")


def _browser() -> tuple[ec.EllipticCurvePrivateKey, bytes, Subscription]:
    ua = ec.generate_private_key(ec.SECP256R1())
    auth = os.urandom(16)
    pub = ua.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    sub = Subscription.parse(
        {
            "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
            "keys": {"p256dh": b64u(pub), "auth": b64u(auth)},
        }
    )
    return ua, auth, sub


def test_push_payload_decrypts_with_independent_rfc8291_implementation() -> None:
    ua, auth, sub = _browser()
    body = encrypt(sub, "வணக்கம் approve?".encode())
    assert http_ece.decrypt(body, private_key=ua, auth_secret=auth, version="aes128gcm") == (
        "வணக்கம் approve?".encode()
    )


def test_push_payload_is_not_plaintext_and_differs_each_time() -> None:
    _, _, sub = _browser()
    a, b = encrypt(sub, b"secret-ish"), encrypt(sub, b"secret-ish")
    assert b"secret-ish" not in a and a != b


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/x",  # not https
        "https://169.254.169.254/latest",  # metadata service
        "https://localhost/x",
        "https://evil.example/fcm.googleapis.com",
        "https://fcm.googleapis.com.evil.example/x",
        "https://user:pw@fcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
    ],
)
def test_push_endpoint_ssrf_guard(endpoint: str) -> None:
    with pytest.raises(PushError):
        check_endpoint(endpoint)


def test_known_push_services_accepted() -> None:
    for e in (
        "https://fcm.googleapis.com/fcm/send/x",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://db5p.notify.windows.com/w/?token=x",
        "https://web.push.apple.com/x",
    ):
        check_endpoint(e)


def test_malformed_subscription_keys_refused() -> None:
    with pytest.raises(PushError):
        Subscription.parse(
            {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "AAAA", "auth": "AAAA"}}
        )


def test_vapid_jwt_verifies_with_the_public_key() -> None:
    priv_s, pub_s = _vapid()
    header = vapid_header(
        vapid_private_key(priv_s), pub_s, "https://fcm.googleapis.com/fcm/send/x", "mailto:a@b.c"
    )
    t_part, k_part = header.removeprefix("vapid ").split(", ")
    token, key = t_part.removeprefix("t="), k_part.removeprefix("k=")
    assert key == pub_s
    pub = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), __import__("base64").urlsafe_b64decode(pub_s + "==")
    )
    claims = jwt.decode(token, pub, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == "mailto:a@b.c"


@respx.mock
def test_web_push_notifier_posts_encrypted_body_with_vapid() -> None:
    ua, auth, sub = _browser()
    priv_s, pub_s = _vapid()
    route = respx.post(sub.endpoint).mock(return_value=httpx.Response(201))
    n = WebPushNotifier(priv_s, pub_s, "mailto:a@b.c")
    msg = Message(kind="approval", lang="en", summary=SUMMARY, link="http://x/helper/approve#t=abc")
    assert asyncio.run(n.send(Contact(push=sub), msg))
    req = route.calls.last.request
    assert req.headers["content-encoding"] == "aes128gcm"
    assert req.headers["authorization"].startswith("vapid t=")
    assert int(req.headers["ttl"]) <= 300
    payload = json.loads(
        http_ece.decrypt(req.content, private_key=ua, auth_secret=auth, version="aes128gcm")
    )
    assert payload["link"].endswith("#t=abc") and "••••9012" in payload["body"]
    assert b"9012" not in req.content  # encrypted on the wire


@respx.mock
def test_web_push_failure_is_reported_not_raised() -> None:
    _, _, sub = _browser()
    priv_s, pub_s = _vapid()
    respx.post(sub.endpoint).mock(return_value=httpx.Response(410))
    n = WebPushNotifier(priv_s, pub_s, "mailto:a@b.c")
    assert not asyncio.run(
        n.send(Contact(push=sub), Message(kind="removed", lang="ta", summary=SUMMARY))
    )


@respx.mock
def test_whatsapp_sends_approved_template_with_masked_params() -> None:
    route = respx.post("https://graph.example/v21.0/PNID/messages").mock(
        return_value=httpx.Response(200, json={"messages": [{"id": "x"}]})
    )
    n = WhatsAppNotifier("PNID", "tok", base_url="https://graph.example/v21.0")
    ok = asyncio.run(
        n.send(
            Contact(phone="+919876500001"),
            Message(
                kind="approval", lang="ta", summary=SUMMARY, link="https://app/helper/approve#t=T"
            ),
        )
    )
    assert ok
    req = route.calls.last.request
    assert req.headers["authorization"] == "Bearer tok"
    body = json.loads(req.content)
    assert body["to"] == "919876500001" and body["type"] == "template"
    assert body["template"]["name"] == "kural_approval_request"
    assert body["template"]["language"]["code"] == "ta"
    params = [p["text"] for p in body["template"]["components"][0]["parameters"]]
    assert params == [SUMMARY.ta, "https://app/helper/approve#t=T"]


@respx.mock
def test_whatsapp_error_returns_false_and_never_follows_redirects() -> None:
    respx.post("https://graph.example/v21.0/PNID/messages").mock(
        return_value=httpx.Response(302, headers={"location": "https://evil.example"})
    )
    n = WhatsAppNotifier("PNID", "tok", base_url="https://graph.example/v21.0")
    assert not asyncio.run(
        n.send(Contact(phone="+919876500001"), Message(kind="pair_otp", lang="en", code="123456"))
    )


def test_routing_prefers_push_and_sends_otps_by_whatsapp_only() -> None:
    push, wa = FakeNotifier(), FakeNotifier()
    r = RoutingNotifier(push=push, whatsapp=wa)
    _, _, sub = _browser()
    both = Contact(phone="+919876500001", push=sub)
    asyncio.run(r.send(both, Message(kind="approval", lang="en", summary=SUMMARY, link="l")))
    asyncio.run(r.send(both, Message(kind="pair_otp", lang="en", code="123456")))
    assert [m.kind for _, m in push.sent] == ["approval"]
    assert [m.kind for _, m in wa.sent] == ["pair_otp"]
    # No channel at all: not sent (the caller fails closed).
    assert not asyncio.run(
        RoutingNotifier(None, None).send(both, Message(kind="approval", lang="en"))
    )


def test_link_kind_is_signed_and_ttl_capped() -> None:
    priv, pub = _ed()
    ring, pring = KeyRing.parse(f"1:{priv}"), KeyRing.parse(f"1:{pub}")
    now = datetime(2026, 12, 6, tzinfo=UTC)
    tok = sign_link(ring, "r", "g", now, kind="secret", ttl=timedelta(hours=3))
    c = verify_link(pring, tok, now)
    assert c.kind == "secret"
    assert c.exp - int(now.timestamp()) == 300  # never more than 5 minutes
    with pytest.raises(PolicyError):
        verify_link(pring, tok, now + timedelta(minutes=5, seconds=1))
