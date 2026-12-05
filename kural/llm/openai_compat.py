"""OpenAI-compatible chat completions with a forced function call. Primary adapter:
Llama models on Groq (``LLM_BASE_URL=https://api.groq.com/openai/v1``); also works with
OpenAI, vLLM, LM Studio and other servers that implement ``/chat/completions`` tools."""

from __future__ import annotations

from typing import Any

import httpx

from kural.llm.http import MAX_OUTPUT_TOKENS, parse_args, post_json
from kural.planner.llm import LLMError, ToolSpec


class OpenAICompatLLM:
    provider = "openai"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout_s: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not (base_url and model):
            raise ValueError("LLM_BASE_URL and LLM_MODEL are required")
        self._base, self._key, self._model = base_url.rstrip("/"), api_key, model
        self._timeout, self._transport = timeout_s, transport

    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        headers = {"authorization": f"Bearer {self._key}"} if self._key else {}
        data = await post_json(
            self._base,
            "/chat/completions",
            headers,
            {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.parameters,
                        },
                    }
                ],
                "tool_choice": {"type": "function", "function": {"name": tool.name}},
                "temperature": 0,
                "max_tokens": MAX_OUTPUT_TOKENS,
            },
            timeout_s=self._timeout,
            provider=self.provider,
            transport=self._transport,
        )
        try:
            calls = data["choices"][0]["message"]["tool_calls"]
            fn = next(c["function"] for c in calls if c["function"]["name"] == tool.name)
        except (KeyError, IndexError, TypeError, StopIteration) as e:
            raise LLMError("openai response has no tool call") from e
        return parse_args(fn.get("arguments"), self.provider)
