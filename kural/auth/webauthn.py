"""Passkeys (WebAuthn) via py_webauthn.

Security decisions:
* User verification is REQUIRED (PIN/biometric on the device), not just presence: a
  passkey alone must not let someone else holding the phone sign in.
* Challenges are random, single-use (Redis GETDEL) and expire in 5 minutes; each is
  bound to its purpose (register / login / reauth) and, where known, to the user.
* Origins and RP ID are exact config values; nothing is taken from the request.
* Attestation "none": we don't gate on authenticator make (accessibility: any
  platform authenticator a user already has must work). Only public keys are stored.
* sign_count must increase when the authenticator reports one (clone detection).
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from typing import Any, Literal

from redis.asyncio import Redis
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import InvalidAuthenticationResponse, InvalidRegistrationResponse
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

Purpose = Literal["register", "login", "reauth"]
CHALLENGE_TTL_S = 300


class PasskeyError(Exception):
    pass


@dataclass(frozen=True)
class NewCredential:
    credential_id: str  # base64url
    public_key: str  # base64url COSE key
    sign_count: int
    transports: list[str]


@dataclass(frozen=True)
class StoredCredential:
    credential_id: str
    public_key: str
    sign_count: int


def _k(cid: str) -> str:
    return f"kural:auth:chal:{cid}"


class Passkeys:
    def __init__(self, redis: Redis, rp_id: str, rp_name: str, origins: list[str]) -> None:
        self.r = redis
        self.rp_id = rp_id
        self.rp_name = rp_name
        self.origins = origins

    async def _save(self, purpose: Purpose, challenge: bytes, user_id: str | None) -> str:
        cid = secrets.token_urlsafe(18)
        rec = {"p": purpose, "c": bytes_to_base64url(challenge), "u": user_id}
        await self.r.set(_k(cid), json.dumps(rec), ex=CHALLENGE_TTL_S)
        return cid

    async def _take(self, cid: str, purpose: Purpose) -> tuple[bytes, str | None]:
        raw = await self.r.getdel(_k(cid))  # single use, even on failure
        if not raw:
            raise PasskeyError("challenge expired")
        rec = json.loads(raw)
        if rec.get("p") != purpose:
            raise PasskeyError("wrong challenge purpose")
        return base64url_to_bytes(rec["c"]), rec.get("u")

    async def registration_options(
        self, user_id: str, user_name: str, exclude: list[str]
    ) -> tuple[str, dict[str, Any]]:
        challenge = secrets.token_bytes(32)
        opts = generate_registration_options(
            rp_id=self.rp_id,
            rp_name=self.rp_name,
            user_id=user_id.encode(),
            user_name=user_name,
            user_display_name=user_name,
            challenge=challenge,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in exclude
            ],
        )
        cid = await self._save("register", challenge, user_id)
        out: dict[str, Any] = json.loads(options_to_json(opts))
        return cid, out

    async def verify_registration(
        self, cid: str, credential: dict[str, Any]
    ) -> tuple[str, NewCredential]:
        challenge, user_id = await self._take(cid, "register")
        if user_id is None:
            raise PasskeyError("challenge has no user")
        try:
            v = verify_registration_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                require_user_verification=True,
            )
        except (InvalidRegistrationResponse, ValueError, KeyError, TypeError) as e:
            raise PasskeyError("registration rejected") from e
        transports = credential.get("response", {}).get("transports") or []
        return user_id, NewCredential(
            credential_id=bytes_to_base64url(v.credential_id),
            public_key=bytes_to_base64url(v.credential_public_key),
            sign_count=v.sign_count,
            transports=[str(t) for t in transports][:8],
        )

    async def authentication_options(
        self, purpose: Purpose, user_id: str | None, allow: list[str]
    ) -> tuple[str, dict[str, Any]]:
        challenge = secrets.token_bytes(32)
        opts = generate_authentication_options(
            rp_id=self.rp_id,
            challenge=challenge,
            # Empty for login: discoverable credentials, so the user needn't type a name.
            allow_credentials=[
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in allow
            ],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        cid = await self._save(purpose, challenge, user_id)
        out: dict[str, Any] = json.loads(options_to_json(opts))
        return cid, out

    async def verify_authentication(
        self,
        cid: str,
        purpose: Purpose,
        credential: dict[str, Any],
        stored: StoredCredential,
    ) -> tuple[str | None, int]:
        """Returns (challenge user id or None, new sign count)."""
        challenge, user_id = await self._take(cid, purpose)
        try:
            v = verify_authentication_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.rp_id,
                expected_origin=self.origins,
                credential_public_key=base64url_to_bytes(stored.public_key),
                credential_current_sign_count=stored.sign_count,
                require_user_verification=True,
            )
        except (InvalidAuthenticationResponse, ValueError, KeyError, TypeError) as e:
            raise PasskeyError("authentication rejected") from e
        return user_id, v.new_sign_count


def credential_id_of(credential: dict[str, Any]) -> str:
    raw = credential.get("rawId") or credential.get("id")
    if not isinstance(raw, str) or not raw or len(raw) > 512:
        raise PasskeyError("bad credential id")
    return raw
