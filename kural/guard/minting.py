"""Token minting. ONLY the Guard may import this (enforced by import-linter).

The private key is loaded only in the API process; the executor container is
not given GUARD_SIGNING_KEYS, so even a compromised executor cannot mint.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from kural.contracts.token import TokenPayload
from kural.core.canonical import canonical_json
from kural.core.clock import Clock
from kural.core.errors import TokenError
from kural.crypto.keyring import KeyRing, ed25519_private
from kural.guard.tokens import TokenKind, b64u
from kural.guard.values import TokenScope


class TokenMinter:
    def __init__(self, private_ring: KeyRing, clock: Clock, ttl_s: int = 60) -> None:
        self._ring = private_ring
        self._clock = clock
        self._ttl = ttl_s

    def mint(
        self,
        *,
        user_id: str,
        run_id: str,
        step_id: str,
        skill_id: str,
        skill_version: int,
        values_hash: str,
        kind: TokenKind,
        scope: TokenScope = "step",
    ) -> str:
        if len(values_hash) != 64:
            raise TokenError("bad values_hash")
        now = self._clock.now()
        payload = TokenPayload(
            user_id=user_id,
            run_id=run_id,
            step_id=step_id,
            skill_id=skill_id,
            skill_version=skill_version,
            values_hash=values_hash,
            nonce=secrets.token_urlsafe(24),
            iat=int(now.timestamp()),
            exp=int((now + timedelta(seconds=self._ttl)).timestamp()),
            kind=kind,
            scope=scope,
        )
        body = canonical_json(payload.model_dump())
        sig = ed25519_private(self._ring).sign(body)
        return f"{b64u(body)}.{b64u(sig)}"
