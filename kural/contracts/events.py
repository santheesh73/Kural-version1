"""WebSocket run events. Payloads never carry secrets or full PII (last4 only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from kural.contracts.common import Bilingual, Strict

EventType = Literal[
    "run.started",
    "step.started",
    "step.passed",
    "step.failed",
    "progress.say",
    "confirm.required",
    "secret.required",
    "result.ready",
    "run.finished",
    "run.blocked",
    "run.cancelled",
    "clarify.required",
    "guardian.pending",
    "guardian.result",
    # The site needs a human (CAPTCHA / unsupported challenge): Kural stops, never solves it.
    "handoff.required",
    # The skill reached an expected CAPTCHA: Kural pauses and asks a human (the user, or
    # their helper) to answer it. data carries short-lived links to the challenge media.
    "captcha.required",
    # A downloaded file passed the type/size scan; data carries a short-lived link.
    "download.ready",
]


class RunEvent(Strict):
    type: EventType
    run_id: str
    seq: int = 0
    step_id: str | None = None
    say: Bilingual | None = None
    read_back: Bilingual | None = None
    input_kind: Literal["numeric", "text"] | None = None
    label: Bilingual | None = None
    speak: Bilingual | None = None
    data: dict[str, Any] | None = None
    reason: str | None = None
    requires: list[Literal["user", "guardian"]] | None = None
    # confirm.required / guardian.pending: when the pending token window closes.
    expires_at: datetime | None = None
    # guardian.result
    decision: Literal["approved", "denied", "expired"] | None = None
