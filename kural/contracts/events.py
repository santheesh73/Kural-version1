"""WebSocket run events. Payloads never carry secrets or full PII (last4 only)."""

from __future__ import annotations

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
