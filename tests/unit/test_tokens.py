from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from kural.contracts.skill import Risk
from kural.core.errors import TokenError
from kural.guard.minting import TokenMinter
from kural.guard.tokens import (
    Expected,
    MemoryNonceStore,
    b64u,
    b64u_dec,
    verify,
    verify_authorisation,
)
from kural.guard.values import values_hash
from tests.conftest import ed_pair

VH = values_hash("practice_submit_request", "submit", {"request_type": "meter_check"})
EXP = Expected(
    user_id="u1",
    run_id="r1",
    step_id="submit",
    skill_id="practice_submit_request",
    skill_version=1,
    values_hash=VH,
    kind="user",
)


def mint(minter: TokenMinter, **over: object) -> str:
    args = dict(
        user_id="u1",
        run_id="r1",
        step_id="submit",
        skill_id="practice_submit_request",
        skill_version=1,
        values_hash=VH,
        kind="user",
    )
    args.update(over)
    return minter.mint(**args)  # type: ignore[arg-type]


@pytest.fixture
def env(guard_keys, clock):
    priv, pub = guard_keys
    return TokenMinter(priv, clock, ttl_s=60), pub, MemoryNonceStore(), clock


async def test_valid(env) -> None:
    m, pub, n, c = env
    p = await verify(mint(m), EXP, public_ring=pub, nonces=n, clock=c)
    assert p.kind == "user" and p.values_hash == VH


async def test_expired(env) -> None:
    m, pub, n, c = env
    tok = mint(m)
    c.advance(61)
    with pytest.raises(TokenError, match="expired"):
        await verify(tok, EXP, public_ring=pub, nonces=n, clock=c)


async def test_wrong_values_hash(env) -> None:
    m, pub, n, c = env
    other = values_hash("practice_submit_request", "submit", {"request_type": "name_change"})
    with pytest.raises(TokenError, match="not bound"):
        await verify(mint(m, values_hash=other), EXP, public_ring=pub, nonces=n, clock=c)


async def test_replay(env) -> None:
    m, pub, n, c = env
    tok = mint(m)
    await verify(tok, EXP, public_ring=pub, nonces=n, clock=c)
    with pytest.raises(TokenError, match="replayed"):
        await verify(tok, EXP, public_ring=pub, nonces=n, clock=c)


@pytest.mark.parametrize(
    "field,val",
    [
        ("step_id", "other"),
        ("run_id", "r2"),
        ("user_id", "u2"),
        ("skill_id", "x_skill"),
        ("skill_version", 2),
    ],
)
async def test_wrong_binding(env, field, val) -> None:
    m, pub, n, c = env
    with pytest.raises(TokenError, match="not bound"):
        await verify(mint(m, **{field: val}), EXP, public_ring=pub, nonces=n, clock=c)


async def test_failed_binding_does_not_burn_nonce(env) -> None:
    m, pub, n, c = env
    tok = mint(m)
    with pytest.raises(TokenError):
        await verify(
            tok, Expected(**{**EXP.__dict__, "step_id": "x"}), public_ring=pub, nonces=n, clock=c
        )
    await verify(tok, EXP, public_ring=pub, nonces=n, clock=c)


async def test_tampered_payload(env) -> None:
    m, pub, n, c = env
    body, sig = mint(m).split(".")
    d = json.loads(b64u_dec(body))
    d["values_hash"] = "0" * 64
    forged = b64u(json.dumps(d).encode()) + "." + sig
    with pytest.raises(TokenError, match="signature"):
        await verify(forged, EXP, public_ring=pub, nonces=n, clock=c)


async def test_tampered_signature(env) -> None:
    m, pub, n, c = env
    body, sig = mint(m).split(".")
    raw = bytearray(b64u_dec(sig))
    raw[0] ^= 1
    with pytest.raises(TokenError, match="signature"):
        await verify(body + "." + b64u(bytes(raw)), EXP, public_ring=pub, nonces=n, clock=c)


async def test_signed_by_other_key(env, clock) -> None:
    _, pub, n, c = env
    other_priv, _ = ed_pair()
    with pytest.raises(TokenError, match="signature"):
        await verify(mint(TokenMinter(other_priv, clock)), EXP, public_ring=pub, nonces=n, clock=c)


async def test_user_token_cannot_stand_in_for_guardian(env) -> None:
    m, pub, n, c = env
    with pytest.raises(TokenError):
        await verify_authorisation(
            {"user": mint(m), "guardian": mint(m)},
            Risk.IRREVERSIBLE,
            EXP,
            public_ring=pub,
            nonces=n,
            clock=c,
        )


async def test_irreversible_requires_both(env) -> None:
    m, pub, n, c = env
    with pytest.raises(TokenError, match="missing guardian"):
        await verify_authorisation(
            {"user": mint(m)}, Risk.IRREVERSIBLE, EXP, public_ring=pub, nonces=n, clock=c
        )
    ok = await verify_authorisation(
        {"user": mint(m), "guardian": mint(m, kind="guardian")},
        Risk.IRREVERSIBLE,
        EXP,
        public_ring=pub,
        nonces=n,
        clock=c,
    )
    assert ok == ["user", "guardian"]


async def test_write_requires_user(env) -> None:
    m, pub, n, c = env
    with pytest.raises(TokenError, match="missing user"):
        await verify_authorisation({}, Risk.WRITE, EXP, public_ring=pub, nonces=n, clock=c)


@settings(max_examples=60, deadline=None)
@given(pos=st.integers(min_value=0, max_value=400), bit=st.integers(min_value=0, max_value=7))
def test_any_bitflip_rejected(pos: int, bit: int) -> None:
    import asyncio
    from datetime import UTC, datetime

    from kural.core.clock import FixedClock

    priv, pub = ed_pair()
    c = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))
    tok = mint(TokenMinter(priv, c)).encode()
    pos %= len(tok)
    mutated = bytearray(tok)
    mutated[pos] ^= 1 << bit
    if bytes(mutated) == tok:
        return
    with pytest.raises(TokenError):
        asyncio.run(
            verify(
                mutated.decode("latin-1"), EXP, public_ring=pub, nonces=MemoryNonceStore(), clock=c
            )
        )
