"""WebAuthn (passkey) server-side interfaces.

TODO(next session): implement with a vetted library (e.g. py_webauthn): registration
options/verification, authentication options/verification, sign_count checks,
attestation policy. Devices table already stores credential_id/public_key/sign_count.
"""

from __future__ import annotations

from typing import Protocol


class PasskeyService(Protocol):
    def registration_options(self, user_id: str) -> dict[str, object]: ...
    def verify_registration(self, user_id: str, response: dict[str, object]) -> str: ...
    def authentication_options(self, user_id: str | None) -> dict[str, object]: ...
    def verify_authentication(self, response: dict[str, object]) -> str: ...


class NotImplementedPasskeys:
    def registration_options(self, user_id: str) -> dict[str, object]:
        raise NotImplementedError

    def verify_registration(self, user_id: str, response: dict[str, object]) -> str:
        raise NotImplementedError

    def authentication_options(self, user_id: str | None) -> dict[str, object]:
        raise NotImplementedError

    def verify_authentication(self, response: dict[str, object]) -> str:
        raise NotImplementedError
