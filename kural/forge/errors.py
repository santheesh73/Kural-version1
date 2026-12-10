"""The Forge's refusal (message safe to show the member, with an HTTP status)."""

from __future__ import annotations

from kural.core.errors import KuralError


class ForgeRuleError(KuralError):
    """A Forge rule refused the action (message is safe to show the member)."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status
