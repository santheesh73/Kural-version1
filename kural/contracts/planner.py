from __future__ import annotations

from typing import Literal

from pydantic import Field

from kural.contracts.common import Strict


class PlannerProposal(Strict):
    """The ONLY thing the planner may output. It is a proposal, never an action.

    Questions to the user are never written by the model: the dialog asks with the
    skill's own authored ``ask`` text, one slot at a time.
    """

    skill_id: str
    # Values the user actually said, placeholders already restored. May still fail the
    # skill's own validation; the dialog re-asks those (it never types them).
    slots: dict[str, str] = Field(default_factory=dict)
    # Slots of this skill with no value yet, in the skill's order (incl. profile ones).
    missing_slots: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    # Second-best skill, offered as a yes/no question when confidence is middling.
    alternative: str | None = None
    # Detected language of the utterance.
    language: Literal["ta", "en"] = "ta"
