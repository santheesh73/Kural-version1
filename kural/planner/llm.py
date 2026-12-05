"""LLM adapter interface. The planner may only receive the user's utterance and
the skill catalog — never page text, secrets or profile values."""

from __future__ import annotations

from typing import Protocol


class LLM(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class FakeLLM:
    """Deterministic offline LLM. Records every prompt so tests can assert that no
    secret/PII/page text ever reaches the model."""

    def __init__(self, response: str = "") -> None:
        self.response = response
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.prompts.append((system, user))
        return self.response


class ProviderLLM:
    """TODO(next session): real provider adapter (HTTP call lives OUTSIDE kural.planner,
    injected here as a callable) with JSON-schema constrained output."""

    def complete(self, system: str, user: str) -> str:
        raise NotImplementedError("real LLM provider not wired yet")
