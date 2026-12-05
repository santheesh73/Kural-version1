"""Anthropic Messages API with a forced tool call (``tool_choice: {type: tool}``)."""

from __future__ import annotations

from typing import Any

import httpx

from kural.llm.http import MAX_OUTPUT_TOKENS, parse_args, post_json
from kural.planner.llm import LLMError, ToolSpec

API_VERSION = "2023-06-01"


class AnthropicLLM:
    provider = "anthropic"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout_s: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not (api_key and model):
            raise ValueError("LLM_API_KEY and LLM_MODEL are required")
        self._base = (base_url or "https://api.anthropic.com").rstrip("/")
        self._key, self._model = api_key, model
        self._timeout, self._transport = timeout_s, transport

    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        data = await post_json(
            self._base,
            "/v1/messages",
            {"x-api-key": self._key, "anthropic-version": API_VERSION},
            {
                "model": self._model,
                "max_tokens": MAX_OUTPUT_TOKENS,
                "system": system,
                "messages": [{"role": "user", "content": user}],
                "tools": [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "input_schema": tool.parameters,
                    }
                ],
                "tool_choice": {"type": "tool", "name": tool.name},
                "temperature": 0,
            },
            timeout_s=self._timeout,
            provider=self.provider,
            transport=self._transport,
        )
        try:
            block = next(
                b
                for b in data["content"]
                if b.get("type") == "tool_use" and b.get("name") == tool.name
            )
        except (KeyError, TypeError, StopIteration) as e:
            raise LLMError("anthropic response has no tool_use block") from e
        return parse_args(block.get("input"), self.provider)
