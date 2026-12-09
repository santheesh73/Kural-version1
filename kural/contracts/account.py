"""Auth + account API contracts (request/response bodies). Never carry full PII:
profile values come back as last4 only; phone numbers are never echoed."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict

DeviceLabel = Field(default="device", max_length=100)


class LoginResult(Strict):
    access_token: str
    user_id: str
    expires_in: int
    # Also set as a readable cookie; the client echoes it in X-CSRF-Token on refresh.
    csrf_token: str | None = None


class PasskeyOptions(Strict):
    challenge_id: str
    # PublicKeyCredentialCreationOptions / RequestOptions JSON (base64url fields).
    options: dict[str, Any]


class RegisterOptionsRequest(Strict):
    display_name: str = Field(min_length=1, max_length=100)


class RegisterVerifyRequest(Strict):
    challenge_id: str = Field(max_length=64)
    credential: dict[str, Any]
    display_name: str = Field(default="", max_length=100)
    device_label: str = DeviceLabel
    lang: Literal["ta", "en"] = "ta"


class PasskeyVerifyRequest(Strict):
    challenge_id: str = Field(max_length=64)
    credential: dict[str, Any]
    device_label: str = DeviceLabel


class OtpSendRequest(Strict):
    phone: str = Field(min_length=10, max_length=20)


class OtpVerifyRequest(Strict):
    phone: str = Field(min_length=10, max_length=20)
    code: str = Field(min_length=6, max_length=6)
    device_label: str = DeviceLabel


class Accepted(Strict):
    accepted: bool = True
    say: Bilingual | None = None


class ReauthResult(Strict):
    access_token: str
    expires_in: int


class MeView(Strict):
    id: str
    display_name: str
    lang: Literal["ta", "en", "ml", "te", "kn"]
    is_admin: bool
    has_otp_phone: bool
    consent_granted: bool


class DeviceInfo(Strict):
    id: str
    label: str
    created_at: datetime
    last_seen_at: datetime | None
    current: bool
    passkeys: int


class ProfileFieldView(Strict):
    field: str
    last4: str
    updated_at: datetime


class SetProfileValue(Strict):
    value: str = Field(min_length=1, max_length=64)


class ConsentGrantRequest(Strict):
    version: str = Field(max_length=16)
    channel: Literal["voice", "touch", "text"] = "touch"


class ConsentState(Strict):
    current_version: str
    granted: bool
    granted_at: datetime | None
    # The notice for current_version, to show and read aloud before granting.
    notice: Bilingual


class DeleteAccountRequest(Strict):
    # Explicit, so a stray empty POST can never erase an account.
    confirm: Literal[True]


class DeletionQueued(Strict):
    job_id: str
    status: str
    say: Bilingual


class CancelResult(Strict):
    status: Literal["cancelled", "cancelling", "succeeded", "blocked", "failed"]
    cancelled: bool
    say: Bilingual | None = None


class LanguageInfo(Strict):
    code: Literal["ta", "en", "ml", "te", "kn"]
    name: Bilingual
    native: str
    # False until every confirmation and read-back string is reviewed by a native
    # speaker; the PWA shows it as "coming soon" and it can't be chosen.
    available: bool


class SetLanguageRequest(Strict):
    lang: Literal["ta", "en", "ml", "te", "kn"]
