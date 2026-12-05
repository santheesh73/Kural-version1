"""LLM adapters' wire formats (respx; no network): forced tool call, key only in its
header, no redirects followed, errors carry no prompt text, factory from settings."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from kural.core.config import Settings
from kural.llm.anthropic import AnthropicLLM
from kural.llm.factory import build_llm, build_planner
from kural.llm.ollama import OllamaLLM
from kural.llm.openai_compat import OpenAICompatLLM
from kural.planner.llm import LLMError, ToolSpec
from kural.planner.planner import FallbackPlanner, KeywordPlanner, LLMPlanner

TOOL = ToolSpec(
    "propose",
    "d",
    {"type": "object", "properties": {"skill_id": {"type": "string"}}, "required": ["skill_id"]},
)
ARGS = {"skill_id": "practice_bill_status"}
GROQ = "https://api.groq.com/openai/v1"


@respx.mock
async def test_openai_compat_forces_the_tool_and_parses_arguments() -> None:
    route = respx.post(f"{GROQ}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "propose", "arguments": json.dumps(ARGS)},
                                }
                            ],
                        }
                    }
                ]
            },
        )
    )
    llm = OpenAICompatLLM(GROQ, "gsk_test", "llama-3.3-70b-versatile")
    assert await llm.call_tool("SYS", "USER", TOOL) == ARGS
    req = route.calls.last.request
    body = json.loads(req.content)
    assert req.headers["authorization"] == "Bearer gsk_test"
    assert body["model"] == "llama-3.3-70b-versatile" and body["temperature"] == 0
    assert body["tool_choice"] == {"type": "function", "function": {"name": "propose"}}
    assert body["tools"][0]["function"]["parameters"] == TOOL.parameters
    assert body["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "USER"},
    ]


@respx.mock
async def test_anthropic_forces_the_tool() -> None:
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "ignored"},
                    {"type": "tool_use", "id": "t1", "name": "propose", "input": ARGS},
                ],
                "stop_reason": "tool_use",
            },
        )
    )
    llm = AnthropicLLM("", "sk-ant-test", "claude-test-model")
    assert await llm.call_tool("SYS", "USER", TOOL) == ARGS
    req = route.calls.last.request
    body = json.loads(req.content)
    assert req.headers["x-api-key"] == "sk-ant-test"
    assert req.headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in req.headers
    assert body["tool_choice"] == {"type": "tool", "name": "propose"}
    assert body["tools"][0]["input_schema"] == TOOL.parameters
    assert body["system"] == "SYS" and body["messages"] == [{"role": "user", "content": "USER"}]


@respx.mock
async def test_ollama_uses_schema_format() -> None:
    route = respx.post("http://ollama:11434/api/chat").mock(
        return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": json.dumps(ARGS)}}
        )
    )
    assert await OllamaLLM("http://ollama:11434", "llama3.1:8b").call_tool("S", "U", TOOL) == ARGS
    body = json.loads(route.calls.last.request.content)
    assert body["format"] == TOOL.parameters and body["stream"] is False


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": "boom USER TEXT"}),
        httpx.Response(302, headers={"location": "https://evil.example/steal"}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": [{"message": {"content": "I'll just say hi"}}]}),
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {"function": {"name": "propose", "arguments": "{not json"}}
                            ]
                        }
                    }
                ]
            },
        ),
        httpx.Response(200, content=b"{" + b" " * (600 * 1024) + b"}"),
    ],
)
@respx.mock
async def test_openai_failures_are_llm_errors_without_content(response: Any) -> None:
    respx.post(f"{GROQ}/chat/completions").mock(return_value=response)
    evil = respx.get("https://evil.example/steal")
    with pytest.raises(LLMError) as e:
        await OpenAICompatLLM(GROQ, "gsk_test", "m").call_tool("S", "USER TEXT", TOOL)
    assert "USER TEXT" not in str(e.value) and "gsk_test" not in str(e.value)
    assert not evil.called


@respx.mock
async def test_timeout_is_an_llm_error() -> None:
    respx.post(f"{GROQ}/chat/completions").mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(LLMError, match="ReadTimeout"):
        await OpenAICompatLLM(GROQ, "k", "m").call_tool("S", "U", TOOL)


@respx.mock
async def test_anthropic_without_tool_use_is_an_error() -> None:
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(200, json={"content": [{"type": "text", "text": "hi"}]})
    )
    with pytest.raises(LLMError):
        await AnthropicLLM("", "k", "m").call_tool("S", "U", TOOL)


def test_adapters_require_config() -> None:
    with pytest.raises(ValueError):
        OpenAICompatLLM("", "k", "m")
    with pytest.raises(ValueError):
        AnthropicLLM("", "", "m")
    with pytest.raises(ValueError):
        OllamaLLM("http://x", "")


def _settings(**kw: Any) -> Settings:
    # Only planner fields matter here; skip the key/secret requirements.
    return Settings.model_construct(**kw)


def test_factory_from_settings() -> None:
    assert build_llm(_settings()) is None
    assert isinstance(build_planner(_settings()), KeywordPlanner)
    groq = _settings(
        planner_provider="openai", llm_base_url=GROQ, llm_api_key="k", llm_model="llama"
    )
    assert isinstance(build_llm(groq), OpenAICompatLLM)
    assert isinstance(build_planner(groq), FallbackPlanner)
    strict = _settings(
        planner_provider="anthropic",
        llm_api_key="k",
        llm_model="m",
        planner_keyword_fallback=False,
    )
    assert isinstance(build_planner(strict), LLMPlanner)
    assert isinstance(
        build_llm(_settings(planner_provider="ollama", llm_base_url="http://o", llm_model="l")),
        OllamaLLM,
    )
