from __future__ import annotations

import base64
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kural.core.clock import FixedClock
from kural.crypto.keyring import KeyRing

ROOT = Path(__file__).resolve().parents[1]


def ed_pair(version: int = 1) -> tuple[KeyRing, KeyRing]:
    k = Ed25519PrivateKey.generate()
    pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return KeyRing({version: k.private_bytes_raw()}), KeyRing({version: pub})


@pytest.fixture
def guard_keys() -> tuple[KeyRing, KeyRing]:
    return ed_pair()


@pytest.fixture
def skill_keys() -> tuple[KeyRing, KeyRing]:
    return ed_pair()


@pytest.fixture
def aes_ring() -> KeyRing:
    return KeyRing({1: os.urandom(32)})


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 12, 5, 10, 0, tzinfo=UTC))


@pytest.fixture
def bill_yaml() -> str:
    return (ROOT / "skills/practice/practice_bill_status.yaml").read_text()


@pytest.fixture
def submit_yaml() -> str:
    return (ROOT / "skills/practice/practice_submit_request.yaml").read_text()


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()
