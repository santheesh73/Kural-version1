"""Build the planner from settings. Models and endpoints come from the environment
only; nothing provider-specific is hard-coded in the planner."""

from __future__ import annotations

from kural.core.config import Settings
from kural.core.spend import SpendCap
from kural.llm.anthropic import AnthropicLLM
from kural.llm.capped import CappedLLM
from kural.llm.ollama import OllamaLLM
from kural.llm.openai_compat import OpenAICompatLLM
from kural.planner.llm import LLM
from kural.planner.planner import FallbackPlanner, KeywordPlanner, LLMPlanner, Planner


def build_llm(settings: Settings) -> LLM | None:
    p = settings.planner_provider
    timeout = settings.llm_timeout_s
    if p == "openai":
        return OpenAICompatLLM(
            settings.llm_base_url, settings.llm_api_key, settings.llm_model, timeout_s=timeout
        )
    if p == "anthropic":
        return AnthropicLLM(
            settings.llm_base_url, settings.llm_api_key, settings.llm_model, timeout_s=timeout
        )
    if p == "ollama":
        return OllamaLLM(settings.llm_base_url, settings.llm_model, timeout_s=timeout)
    return None


def build_planner(settings: Settings, cap: SpendCap | None = None) -> Planner:
    llm = build_llm(settings)
    if llm is None:
        return KeywordPlanner()
    planner = LLMPlanner(CappedLLM(llm, cap) if cap is not None else llm)
    return (
        FallbackPlanner(planner, KeywordPlanner()) if settings.planner_keyword_fallback else planner
    )
