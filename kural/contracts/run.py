from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from kural.contracts.common import Bilingual, Strict

RunStatus = Literal[
    "queued", "running", "awaiting_confirm", "awaiting_secret", "succeeded", "blocked", "failed"
]
StepStatus = Literal["pending", "running", "passed", "failed", "blocked", "awaiting"]


class StartRunRequest(Strict):
    utterance: str = Field(default="", max_length=500)
    lang: Literal["ta", "en"] = "ta"
    # Set when answering Kural's question in an ongoing conversation.
    dialog_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    # STT confidence for spoken answers (None for typed); silence = mic heard nothing.
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    silence: bool = False

    @model_validator(mode="after")
    def _non_empty(self) -> StartRunRequest:
        if not self.utterance.strip() and not (self.silence and self.dialog_id):
            raise ValueError("utterance is required")
        return self


StartStatus = Literal[
    "started", "needs_input", "no_match", "cancelled", "consent_required", "busy", "form"
]


class StartRunResponse(Strict):
    status: StartStatus
    run_id: str | None = None
    skill_id: str | None = None
    # Send back with the user's answer while status is "needs_input".
    dialog_id: str | None = None
    # What kind of answer Kural is waiting for (the PWA shows yes/no buttons for
    # profile_offer and confirm_skill).
    expect: (
        Literal["slot", "profile_offer", "confirm_skill", "rephrase", "explore_offer"] | None
    ) = None
    say: Bilingual | None = None
    # status "form": the form copilot's session (docs/form-copilot.md).
    form_id: str | None = None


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
