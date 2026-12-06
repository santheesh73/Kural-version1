"""Guardian (trusted helper) pairing codes.

The user reads a 6-digit pairing code to their helper; only an HMAC of it is stored.
The helper then proves control of their phone with a WhatsApp OTP, and the user gives
the final yes by voice (see kural/api/guardian_service.py).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets


def new_pairing_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_code(pepper: bytes, code: str) -> str:
    return hmac.new(pepper, code.encode(), hashlib.sha256).hexdigest()


def check_code(pepper: bytes, code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_code(pepper, code), stored_hash)
