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
    # Empty is allowed only together with silence=true (the mic heard nothing).
    utterance: str = Field(default="", max_length=200)
    # STT confidence for spoken answers; omitted for typed answers (text fallback).
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    silence: bool = False
    # True when the answer came from speech recognition. A spoken "yes" whose provider
    # gives no confidence is only accepted when said twice in a row.
    spoken: bool = False


class SecretRequest(Strict):
    value: str = Field(min_length=1, max_length=64)


class RunView(Strict):
    run_id: str
    skill_id: str | None
    status: RunStatus
