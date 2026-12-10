"""Confirmation token codec + verification (public-key side).

Format: base64url(canonical_json(payload)) "." base64url(ed25519_sig).
Minting lives in kural.guard.minting, which only the Guard (API process) imports
and which needs the private key the executor container never receives.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from dataclasses import dataclass
from typing import Literal, Protocol

from cryptography.exceptions import InvalidSignature
from pydantic import ValidationError

from kural.contracts.skill import Risk
from kural.contracts.token import TokenPayload
from kural.core.clock import Clock
from kural.core.errors import TokenError
from kural.crypto.keyring import KeyRing, ed25519_public
from kural.guard.values import TokenScope

TokenKind = Literal["user", "guardian"]


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class NonceStore(Protocol):
    async def claim(self, nonce: str, ttl_s: int) -> bool:
        """Atomically mark nonce used. True only the first time."""
        ...


class MemoryNonceStore:
    def __init__(self) -> None:
        self._seen: set[str] = set()

    async def claim(self, nonce: str, ttl_s: int) -> bool:
        if nonce in self._seen:
            return False
        self._seen.add(nonce)
        return True


class RedisNonceStore:
    def __init__(self, redis: object) -> None:
        self._r = redis

    async def claim(self, nonce: str, ttl_s: int) -> bool:
        # SET NX is atomic: two concurrent verifies can't both win.
        ok = await self._r.set(f"kural:nonce:{nonce}", "1", nx=True, ex=max(ttl_s, 1))  # type: ignore[attr-defined]
        return bool(ok)


@dataclass(frozen=True)
class Expected:
    user_id: str
    run_id: str
    step_id: str
    skill_id: str
    skill_version: int
    values_hash: str
    kind: TokenKind
    scope: TokenScope = "step"


def decode_unverified(token: str) -> TokenPayload:
    try:
        payload_b64, _ = token.split(".", 1)
        return TokenPayload.model_validate(json.loads(b64u_dec(payload_b64)))
    except (ValueError, ValidationError, binascii.Error) as e:
        raise TokenError("malformed token") from e


def _check_signature(token: str, ring: KeyRing) -> TokenPayload:
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        payload_bytes = b64u_dec(payload_b64)
        sig = b64u_dec(sig_b64)
    except (ValueError, binascii.Error) as e:
        raise TokenError("malformed token") from e
    for ver in reversed(ring.versions()):
        try:
            ed25519_public(ring, ver).verify(sig, payload_bytes)
            break
        except (InvalidSignature, ValueError):
            continue
    else:
        raise TokenError("bad signature")
    try:
        return TokenPayload.model_validate(json.loads(payload_bytes))
    except (ValueError, ValidationError) as e:
        raise TokenError("malformed payload") from e


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


async def verify(
    token: str,
    expected: Expected,
    *,
    public_ring: KeyRing,
    nonces: NonceStore,
    clock: Clock,
) -> TokenPayload:
    """Verify signature, binding, expiry, then burn the nonce (single use).

    The nonce is claimed LAST so a token that fails binding checks can't be used
    to burn a legitimate nonce, and a replayed valid token is always rejected.
    """
    p = _check_signature(token, public_ring)
    now = int(clock.now().timestamp())
    if now >= p.exp:
        raise TokenError("expired")
    if p.iat > now + 5:
        raise TokenError("issued in the future")
    checks = [
        _eq(p.user_id, expected.user_id),
        _eq(p.run_id, expected.run_id),
        _eq(p.step_id, expected.step_id),
        _eq(p.skill_id, expected.skill_id),
        p.skill_version == expected.skill_version,
        _eq(p.values_hash, expected.values_hash),
        _eq(p.kind, expected.kind),
        _eq(p.scope, expected.scope),
    ]
    if not all(checks):
        raise TokenError("token not bound to this step/values")
    if not await nonces.claim(p.nonce, ttl_s=max(p.exp - now, 1) + 60):
        raise TokenError("token replayed")
    return p


def required_kinds(risk: Risk, guardian_required: bool = False) -> list[TokenKind]:
    # A skill author may demand a guardian on any write step; irreversible always needs one.
    if risk == Risk.IRREVERSIBLE or (risk == Risk.WRITE and guardian_required):
        return ["user", "guardian"]
    if risk == Risk.WRITE:
        return ["user"]
    return []


async def verify_authorisation(
    tokens: dict[TokenKind, str],
    risk: Risk,
    base: Expected,
    *,
    public_ring: KeyRing,
    nonces: NonceStore,
    clock: Clock,
    guardian_required: bool = False,
) -> list[TokenKind]:
    """Every required kind must be present and valid. Returns confirmed_by."""
    confirmed: list[TokenKind] = []
    for kind in required_kinds(risk, guardian_required):
        tok = tokens.get(kind)
        if tok is None:
            raise TokenError(f"missing {kind} token")
        exp = Expected(**{**base.__dict__, "kind": kind})
        await verify(tok, exp, public_ring=public_ring, nonces=nonces, clock=clock)
        confirmed.append(kind)
    return confirmed
