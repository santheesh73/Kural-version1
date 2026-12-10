"""Shared HTTP plumbing for LLM adapters.

Security: keys travel only in their header and are never logged; prompts and
responses are never logged (they contain the user's words); errors carry the status
code or exception type only; redirects are not followed (the key must never be sent
to wherever a redirect points); response size is capped.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from kural.core.observability import LLM_SECONDS
from kural.core.profile import egress_client
from kural.planner.llm import LLMError

MAX_RESPONSE_BYTES = 512 * 1024
MAX_OUTPUT_TOKENS = 400


async def post_json(
    base_url: str,
    path: str,
    headers: dict[str, str],
    body: dict[str, Any],
    *,
    timeout_s: float,
    provider: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        async with egress_client(
            base_url=base_url,
            headers=headers,
            timeout=timeout_s,
            follow_redirects=False,
            transport=transport,
        ) as c:
            r = await c.post(path, json=body)
    except httpx.HTTPError as e:
        raise LLMError(f"{provider} transport error: {type(e).__name__}") from e
    finally:
        LLM_SECONDS.labels(provider=provider).observe(time.perf_counter() - t0)
    if r.status_code != 200:
        raise LLMError(f"{provider} http {r.status_code}")
    if len(r.content) > MAX_RESPONSE_BYTES:
        raise LLMError(f"{provider} response too large")
    try:
        data = r.json()
    except ValueError as e:
        raise LLMError(f"{provider} response is not JSON") from e
    if not isinstance(data, dict):
        raise LLMError(f"{provider} response is not an object")
    return data


def parse_args(raw: Any, provider: str) -> dict[str, Any]:
    """Tool arguments arrive as a JSON string (OpenAI/Ollama) or an object."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise LLMError(f"{provider} tool arguments are not JSON") from e
    if not isinstance(raw, dict):
        raise LLMError(f"{provider} tool arguments are not an object")
    return raw
