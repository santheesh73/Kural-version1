from __future__ import annotations

from typing import Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict


class PlannerProposal(Strict):
    """The ONLY thing the planner may output. It is a proposal, never an action."""

    skill_id: str
    slots: dict[str, str] = Field(default_factory=dict)
    missing_slots: list[str] = Field(default_factory=list)
    clarifying_question: Bilingual | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    # Detected language of the utterance; replies are spoken in it.
    language: Literal["ta", "en"] = "ta"
