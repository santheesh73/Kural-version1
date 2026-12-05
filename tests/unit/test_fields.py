from __future__ import annotations

import os

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kural.crypto.fields import DecryptError, FieldCipher, decrypt_field, encrypt_field
from kural.crypto.keyring import KeyRing


@given(st.text(max_size=200))
def test_roundtrip(pt: str) -> None:
    c = FieldCipher(KeyRing({1: b"k" * 32}))
    assert decrypt_field(c, "service_number", encrypt_field(c, "service_number", pt)) == pt


def test_nondeterministic(aes_ring: KeyRing) -> None:
    c = FieldCipher(aes_ring)
    assert c.encrypt("f", "x") != c.encrypt("f", "x")


def test_field_binding(aes_ring: KeyRing) -> None:
    c = FieldCipher(aes_ring)
    ct = c.encrypt("service_number", "123456789012")
    with pytest.raises(DecryptError):
        c.decrypt("phone", ct)


def test_tamper_detected(aes_ring: KeyRing) -> None:
    c = FieldCipher(aes_ring)
    ct = c.encrypt("f", "secret")
    bad = ct[:-2] + ("A" if ct[-2] != "A" else "B") + ct[-1]
    with pytest.raises(DecryptError):
        c.decrypt("f", bad)


def test_key_rotation() -> None:
    k1, k2 = os.urandom(32), os.urandom(32)
    old = FieldCipher(KeyRing({1: k1}))
    ct1 = old.encrypt("f", "hello")
    new = FieldCipher(KeyRing({1: k1, 2: k2}))
    assert new.decrypt("f", ct1) == "hello"
    ct2 = new.rotate("f", ct1)
    assert new.key_version_of(ct2) == 2
    with pytest.raises(DecryptError):
        FieldCipher(KeyRing({2: os.urandom(32)})).decrypt("f", ct2)
    # retiring v1 still decrypts rotated data
    assert FieldCipher(KeyRing({2: k2})).decrypt("f", ct2) == "hello"


def test_keyring_parse_rejects_bad_length() -> None:
    from kural.core.errors import ConfigError

    with pytest.raises(ConfigError):
        KeyRing.parse("1:AAAA", expected_len=32)
