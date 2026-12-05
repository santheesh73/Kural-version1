from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from kural.contracts.common import Bilingual, Strict
from kural.contracts.skill import Action, Risk


class ReceiptAction(Strict):
    step_id: str
    action: Action
    risk: Risk
    confirmed_by: list[Literal["user", "guardian"]] = Field(default_factory=list)
    masked_values: dict[str, str] = Field(default_factory=dict)


class Receipt(Strict):
    run_id: str
    skill_id: str
    started_at: datetime
    ended_at: datetime
    outcome: Literal["succeeded", "blocked", "failed", "cancelled"]
    spoken_summary: Bilingual
    actions: list[ReceiptAction]
    screenshot_ref: str | None = None
