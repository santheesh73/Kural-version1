from __future__ import annotations

from typing import Literal

from pydantic import Field

from kural.contracts.common import Strict

RunStatus = Literal[
    "queued", "running", "awaiting_confirm", "awaiting_secret", "succeeded", "blocked", "failed"
]
StepStatus = Literal["pending", "running", "passed", "failed", "blocked", "awaiting"]


class StartRunRequest(Strict):
    utterance: str = Field(min_length=1, max_length=500)
    lang: Literal["ta", "en"] = "ta"


class ConfirmRequest(Strict):
    utterance: str = Field(min_length=1, max_length=200)


class SecretRequest(Strict):
    value: str = Field(min_length=1, max_length=64)


class RunView(Strict):
    run_id: str
    skill_id: str | None
    status: RunStatus
