from __future__ import annotations

from datetime import date, datetime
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
    skill_version: int = Field(ge=1)
    # True if any step used a reviewed repair (locator change) during this run.
    repaired: bool = False
    # Encrypted screenshot references (secret fields masked before capture).
    screenshot_refs: list[str] = Field(default_factory=list)
    # Receipts are deleted after this time per the retention policy.
    expires_at: datetime | None = None
    # v2: due dates the signed skill marks as reminder_hints (typed date extracts only),
    # so a reminder can be offered from this run. Never any other extracted value.
    due_dates: dict[str, date] = Field(default_factory=dict)
