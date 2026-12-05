"""Short-lived signed links for downloaded files.

The link is an HMAC over (file id, user id, expiry) with a key derived from the API's
JWT secret, valid 5 minutes. It works without an Authorization header (so a screen
reader / PDF viewer can open it), but only for that user's file, only until expiry,
and only while the file itself has not expired (15 min, then purged).
"""

from __future__ import annotations

import hashlib
import hmac
import time

URL_TTL_S = 300


def _key(secret: str) -> bytes:
    return hmac.new(secret.encode(), b"kural-file-url-v1", hashlib.sha256).digest()


def sign(secret: str, file_id: str, user_id: str, now: float | None = None) -> tuple[int, str]:
    exp = int((now if now is not None else time.time()) + URL_TTL_S)
    msg = f"{file_id}|{user_id}|{exp}".encode()
    return exp, hmac.new(_key(secret), msg, hashlib.sha256).hexdigest()


def verify(
    secret: str, file_id: str, user_id: str, exp: int, sig: str, now: float | None = None
) -> bool:
    if exp < int(now if now is not None else time.time()):
        return False
    msg = f"{file_id}|{user_id}|{exp}".encode()
    good = hmac.new(_key(secret), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(good, sig)
