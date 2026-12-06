"""Web Push (RFC 8030) with message encryption (RFC 8291, aes128gcm / RFC 8188) and
VAPID (RFC 8292), on `cryptography` only.

Security notes:
- The push endpoint comes from the helper's browser, i.e. it is attacker-controllable
  input. It is only ever POSTed to if it is https on a known push-service host (no
  SSRF into our network), and redirects are never followed.
- Payloads are end-to-end encrypted to the helper's browser key; the push service sees
  ciphertext only. Payloads still carry masked values only (defence in depth).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

# Push services browsers use today. Anything else is refused (SSRF guard).
PUSH_HOST_SUFFIXES = (
    "fcm.googleapis.com",
    "android.googleapis.com",
    "updates.push.services.mozilla.com",
    "notify.windows.com",
    "push.apple.com",
)
RECORD_SIZE = 4096
MAX_PAYLOAD = 3000  # well under one record; our messages are short


class PushError(Exception):
    pass


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: bytes  # browser's P-256 public key, uncompressed (65 bytes)
    auth: bytes  # 16-byte auth secret

    @staticmethod
    def parse(raw: dict[str, object]) -> Subscription:
        """Validate a PushSubscription.toJSON() object from the helper's browser."""
        try:
            endpoint = str(raw["endpoint"])
            keys = raw["keys"]
            if not isinstance(keys, dict):
                raise TypeError
            p256dh = b64u_dec(str(keys["p256dh"]))
            auth = b64u_dec(str(keys["auth"]))
        except (KeyError, TypeError, ValueError) as e:
            raise PushError("malformed push subscription") from e
        if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
            raise PushError("malformed push subscription keys")
        check_endpoint(endpoint)
        return Subscription(endpoint, p256dh, auth)

    def to_json(self) -> str:
        return json.dumps(
            {
                "endpoint": self.endpoint,
                "keys": {"p256dh": b64u(self.p256dh), "auth": b64u(self.auth)},
            }
        )


def check_endpoint(endpoint: str) -> None:
    u = urlsplit(endpoint)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or u.username or u.password or len(endpoint) > 1024:
        raise PushError("push endpoint must be a plain https URL")
    if u.port not in (None, 443):
        raise PushError("push endpoint port not allowed")
    if not any(host == s or host.endswith("." + s) for s in PUSH_HOST_SUFFIXES):
        raise PushError("push endpoint host is not a known push service")


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(
    sub: Subscription,
    plaintext: bytes,
    *,
    salt: bytes | None = None,
    sender_key: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """RFC 8291 §3.4 / RFC 8188: one aes128gcm record, sender key in the header keyid."""
    if len(plaintext) > MAX_PAYLOAD:
        raise PushError("push payload too large")
    salt = salt or os.urandom(16)
    as_priv = sender_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = as_priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sub.p256dh)
    shared = as_priv.exchange(ec.ECDH(), ua_pub)
    # IKM = HKDF(auth_secret, ecdh_secret, "WebPush: info" 0x00 ua_public as_public, 32)
    prk_key = _hmac(sub.auth, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + sub.p256dh + as_pub + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    # 0x02 = padding delimiter of the last (only) record.
    body = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack("!IB", RECORD_SIZE, len(as_pub)) + as_pub
    return header + body


def vapid_private_key(raw_b64u: str) -> ec.EllipticCurvePrivateKey:
    d = int.from_bytes(b64u_dec(raw_b64u), "big")
    return ec.derive_private_key(d, ec.SECP256R1())


def vapid_header(
    priv: ec.EllipticCurvePrivateKey,
    public_b64u: str,
    endpoint: str,
    subject: str,
    now: float | None = None,
) -> str:
    """RFC 8292: `vapid t=<ES256 JWT>, k=<public key>`; audience = push service origin."""
    u = urlsplit(endpoint)
    claims = {
        "aud": f"{u.scheme}://{u.netloc}",
        "exp": int((now or time.time()) + 12 * 3600),
        "sub": subject,
    }
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{head}.{body}".encode()
    r, s = decode_dss_signature(priv.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    sig = b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={head}.{body}.{sig}, k={public_b64u}"
