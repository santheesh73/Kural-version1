"""Skill Forge interfaces (implemented in phase 9).

Invariants every implementation must keep:
- Typed values are replaced by ``{placeholders}`` at capture time; raw values are
  never stored, logged or sent anywhere.
- Captured targets become semantic locators only ({role,name}|{label}|{text}|
  {placeholder}); a target without one is rejected, never turned into CSS/XPath.
- The compiler only produces a *draft*; publishing needs a different reviewer and
  server-side signing.
"""

from __future__ import annotations

from typing import Protocol

from kural.contracts.common import Strict
from kural.contracts.skill import Action, Locator, Skill


class CapturedStep(Strict):
    action: Action
    url: str | None = None
    locator: Locator | None = None
    # Already a template such as "{service_number}"; never a literal typed value.
    value_template: str | None = None
    secret: bool = False


class Recorder(Protocol):
    async def start(self, recording_id: str, start_url: str) -> None: ...
    async def stop(self, recording_id: str) -> list[CapturedStep]: ...


class Compiler(Protocol):
    def compile(self, skill_id: str, steps: list[CapturedStep]) -> Skill: ...
