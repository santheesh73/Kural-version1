"""An LLM wrapper that takes a unit from the global daily cap (``kural.core.spend``)
before each call. Past the cap it raises ``LLMError``, so ``FallbackPlanner`` answers
with the keyword planner instead."""

from __future__ import annotations

from typing import Any

from kural.core.spend import SpendCap
from kural.planner.llm import LLM, LLMError, ToolSpec


class CappedLLM:
    def __init__(self, inner: LLM, cap: SpendCap) -> None:
        self.inner, self.cap = inner, cap

    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        if not await self.cap.take("llm"):
            raise LLMError("daily LLM cap reached")
        return await self.inner.call_tool(system, user, tool)
