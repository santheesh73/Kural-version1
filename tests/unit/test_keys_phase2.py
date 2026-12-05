"""Phase 2 keys: JWT rotation, guardian links, VAPID generation."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import jwt as pyjwt
import pytest

from kural.auth.jwt import decode, issue
from kural.core.errors import PolicyError
from kural.crypto.keyring import KeyRing
from kural.guardian.links import link_hash, sign_link, verify_link
from scripts.gen_keys import generate

OLD = "o" * 40
NEW = "n" * 40


def test_jwt_roundtrip_and_claims() -> None:
    c = decode(NEW, issue(NEW, "u1", 60))
    assert c["sub"] == "u1" and c["typ"] == "access"


def test_jwt_previous_secret_accepted_during_rotation() -> None:
    old_token = issue(OLD, "u1", 60)
    assert decode(NEW, old_token, previous=[OLD])["sub"] == "u1"
    with pytest.raises(pyjwt.InvalidTokenError):
        decode(NEW, old_token)  # once OLD is dropped, its tokens die


def test_jwt_rejects_alg_none_and_missing_kid() -> None:
    forged = pyjwt.encode({"sub": "admin", "aud": "kural"}, key=None, algorithm="none")
    with pytest.raises(pyjwt.InvalidTokenError):
        decode(NEW, forged)


def test_jwt_rejects_wrong_typ() -> None:
    from kural.auth.jwt import kid_of

    now = datetime.now(UTC)
    tok = pyjwt.encode(
        {
            "sub": "u",
            "aud": "kural",
            "iss": "kural-api",
            "iat": now,
            "exp": now + timedelta(minutes=1),
            "typ": "refresh",
        },
        NEW,
        algorithm="HS256",
        headers={"kid": kid_of(NEW)},
    )
    with pytest.raises(pyjwt.InvalidTokenError, match="type"):
        decode(NEW, tok)


def _link_rings() -> tuple[KeyRing, KeyRing]:
    k = generate()
    return (
        KeyRing.parse(k["GUARDIAN_LINK_KEYS"], expected_len=32),
        KeyRing.parse(k["GUARDIAN_LINK_PUBLIC_KEYS"], expected_len=32),
    )


def test_guardian_link_roundtrip() -> None:
    priv, pub = _link_rings()
    now = datetime.now(UTC)
    tok = sign_link(priv, "req-1", "g-1", now)
    c = verify_link(pub, tok, now + timedelta(minutes=4))
    assert (c.request_id, c.guardian_id) == ("req-1", "g-1")
    assert len(link_hash(tok)) == 64 and link_hash(tok) != tok


def test_guardian_link_expires_after_5_minutes() -> None:
    priv, pub = _link_rings()
    now = datetime.now(UTC)
    tok = sign_link(priv, "r", "g", now)
    with pytest.raises(PolicyError, match="expired"):
        verify_link(pub, tok, now + timedelta(minutes=5, seconds=1))


def test_guardian_link_tamper_and_wrong_key_rejected() -> None:
    priv, pub = _link_rings()
    _, other_pub = _link_rings()
    now = datetime.now(UTC)
    tok = sign_link(priv, "r", "g", now)
    body, sig = tok.split(".")
    forged_body = (
        base64.urlsafe_b64encode(base64.urlsafe_b64decode(body + "==").replace(b'"r"', b'"x"'))
        .decode()
        .rstrip("=")
    )
    for bad in (f"{forged_body}.{sig}", "garbage", tok + "x"):
        with pytest.raises(PolicyError):
            verify_link(pub, bad, now)
    with pytest.raises(PolicyError):
        verify_link(other_pub, tok, now)


def test_vapid_keys_are_p256() -> None:
    from cryptography.hazmat.primitives.asymmetric import ec

    k = generate()
    pub = base64.urlsafe_b64decode(k["VAPID_PUBLIC_KEY"] + "==")
    priv = base64.urlsafe_b64decode(k["VAPID_PRIVATE_KEY"] + "==")
    assert len(pub) == 65 and pub[0] == 4 and len(priv) == 32
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub)
