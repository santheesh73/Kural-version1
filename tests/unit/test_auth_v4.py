"""Phase 4 auth helpers: OTP normalisation/hashing, JWT session claims, device keys,
re-auth window, last4 masking."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from kural.api.deps import CurrentUser, recently_authenticated
from kural.auth.jwt import decode, issue
from kural.auth.otp import contact_hash, normalise_phone
from kural.auth.sessions import sha, valid_device_key
from kural.core.clock import FixedClock
from kural.profile.service import last4_of

SECRET = "s" * 40


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("98765 43210", "+919876543210"),
        ("+91-98765-43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("12345", None),
        ("98765abc10", None),
    ],
)
def test_phone_normalisation(raw: str, want: str | None) -> None:
    assert normalise_phone(raw) == want


def test_contact_hash_is_keyed_and_stable() -> None:
    a = contact_hash(b"pepper-one-123456", "+919876543210")
    assert a == contact_hash(b"pepper-one-123456", "+919876543210")
    assert a != contact_hash(b"pepper-two-123456", "+919876543210")
    assert "9876543210" not in a and len(a) == 64


def test_access_token_carries_session_and_auth_time() -> None:
    at = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    sid = str(uuid4())
    claims = decode(SECRET, issue(SECRET, "u", 900, sid=sid, auth_at=at))
    assert claims["sid"] == sid and claims["aat"] == int(at.timestamp())
    assert claims["exp"] - claims["iat"] == 900  # type: ignore[operator]


def test_device_key_shape() -> None:
    assert valid_device_key("A" * 43)
    assert not valid_device_key(None) and not valid_device_key("short")
    assert not valid_device_key("é" * 43)
    assert sha("x") != "x" and len(sha("x")) == 64


def _st(now: datetime, window: int = 300) -> SimpleNamespace:
    return SimpleNamespace(clock=FixedClock(now), settings=SimpleNamespace(reauth_window_s=window))


def test_reauth_window() -> None:
    now = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    fresh = CurrentUser(uuid4(), False, "sid", now - timedelta(seconds=60))
    stale = CurrentUser(uuid4(), False, "sid", now - timedelta(seconds=301))
    never = CurrentUser(uuid4(), False, "sid", None)
    assert recently_authenticated(fresh, _st(now)) is fresh  # type: ignore[arg-type]
    for u in (stale, never):
        with pytest.raises(HTTPException) as e:
            recently_authenticated(u, _st(now))  # type: ignore[arg-type]
        assert e.value.status_code == 401 and e.value.detail == "reauth_required"


def test_last4_never_reveals_short_values() -> None:
    assert last4_of("123456789012") == "9012"
    assert last4_of("1234") == "" and last4_of("12") == ""
