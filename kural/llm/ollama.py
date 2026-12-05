"""Ollama ``/api/chat`` with structured output: ``format`` is the tool's JSON Schema,
so the reply content is the tool arguments as JSON. For self-hosted Llama models."""

from __future__ import annotations

from typing import Any

import httpx

from kural.llm.http import MAX_OUTPUT_TOKENS, parse_args, post_json
from kural.planner.llm import LLMError, ToolSpec


class OllamaLLM:
    provider = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout_s: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not (base_url and model):
            raise ValueError("LLM_BASE_URL and LLM_MODEL are required")
        self._base, self._model = base_url.rstrip("/"), model
        self._timeout, self._transport = timeout_s, transport

    async def call_tool(self, system: str, user: str, tool: ToolSpec) -> dict[str, Any]:
        data = await post_json(
            self._base,
            "/api/chat",
            {},
            {
                "model": self._model,
                "stream": False,
                "format": tool.parameters,
                "messages": [
                    {
                        "role": "system",
                        "content": f"{system}\n\nReply with the arguments of `{tool.name}` "
                        "as JSON only.",
                    },
                    {"role": "user", "content": user},
                ],
                "options": {"temperature": 0, "num_predict": MAX_OUTPUT_TOKENS},
            },
            timeout_s=self._timeout,
            provider=self.provider,
            transport=self._transport,
        )
        try:
            content = data["message"]["content"]
        except (KeyError, TypeError) as e:
            raise LLMError("ollama response has no message") from e
        return parse_args(content, self.provider)
