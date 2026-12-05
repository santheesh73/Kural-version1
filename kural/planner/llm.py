"""LLM interface the planner is given. The planner never does I/O itself: an adapter
(``kural.llm``, which may use the network) is injected. The only thing the model may
return is the arguments of ONE forced tool call, which the planner then validates.

The planner may only send the model the skill catalogue and the user's utterance with
numbers/ids replaced by placeholders: never page text, secrets or profile values.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(Exception):
    """Transport/provider failure (timeout, HTTP error, no tool call). Messages carry
    no prompt or response text."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema of the tool arguments


class LLM(Protocol):
    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]: ...


class FakeLLM:
    """Deterministic offline LLM for tests. Returns canned tool arguments (or raises)
    and records every prompt so tests can assert what the model was shown."""

    def __init__(
        self,
        response: dict[str, Any] | str | Exception | Callable[[str, str], Any] | None = None,
    ) -> None:
        self.response = response
        self.prompts: list[tuple[str, str]] = []
        self.tools: list[ToolSpec] = []

    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        self.prompts.append((system, user))
        self.tools.append(tool)
        r = self.response(system, user) if callable(self.response) else self.response
        if isinstance(r, Exception):
            raise r
        # Strings and other shapes pass through untouched so validation sees exactly
        # what a misbehaving model would return.
        return r  # type: ignore[return-value]
