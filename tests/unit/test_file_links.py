from __future__ import annotations

from kural.api import files

S = "s" * 48


def test_roundtrip() -> None:
    exp, sig = files.sign(S, "f1", "u1", now=1000)
    assert files.verify(S, "f1", "u1", exp, sig, now=1000 + files.URL_TTL_S - 1)


def test_expired_wrong_user_wrong_file_wrong_key_rejected() -> None:
    exp, sig = files.sign(S, "f1", "u1", now=1000)
    assert not files.verify(S, "f1", "u1", exp, sig, now=exp + 1)
    assert not files.verify(S, "f1", "u2", exp, sig, now=1000)
    assert not files.verify(S, "f2", "u1", exp, sig, now=1000)
    assert not files.verify("x" * 48, "f1", "u1", exp, sig, now=1000)
    assert not files.verify(S, "f1", "u1", exp + 600, sig, now=1000)  # can't extend expiry
