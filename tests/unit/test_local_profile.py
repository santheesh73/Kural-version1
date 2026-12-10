"""Local-only mode (docs/local-mode.md): the startup self-check, the runtime guard on
provider HTTP clients, and the network-blocking harness the local eval relies on."""

from __future__ import annotations

import socket

import httpx
import pytest

from evals.local.netguard import blocked_network
from kural.core.config import Settings, get_settings
from kural.core.profile import (
    CloudCallBlockedError,
    CloudProviderError,
    active_providers,
    egress_client,
    is_local_host,
    self_check,
)
from kural.llm.openai_compat import OpenAICompatLLM
from kural.planner.llm import ToolSpec
from kural.voice.sarvam import SarvamSTT

LOCAL = {
    "kural_profile": "local",
    "planner_provider": "ollama",
    "llm_base_url": "http://ollama:11434",
    "llm_model": "llama3.1:8b",
    "voice_stt_providers": ["local"],
    "voice_tts_providers": ["local"],
    "voice_local_url": "http://voice-local:8090",
    "whatsapp_phone_number_id": "",
    "whatsapp_token": "",
    "telephony_provider": "none",
    "vapid_private_key": "k",
    "vapid_public_key": "k",
}


def _s(**kw: object) -> Settings:
    return Settings(**{**LOCAL, **kw})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("10.1.2.3", True),
        ("192.168.0.9", True),
        ("localhost", True),
        ("ollama", True),
        ("voice-local", True),
        ("gpu-box.lan", True),
        ("api.sarvam.ai", False),
        ("api.groq.com", False),
        ("8.8.8.8", False),
        ("graph.facebook.com", False),
        ("", False),
    ],
)
def test_local_hosts(host: str, local: bool) -> None:
    assert is_local_host(host) is local


def test_a_local_configuration_starts_and_lists_its_providers() -> None:
    lines = self_check(_s())
    assert "planner: ollama (local, ollama)" in lines
    assert "stt: local (local, voice-local)" in lines
    assert "ocr: tesseract (local, in process)" in lines
    # Push needs the browsers' cloud push services: never built in the local profile.
    assert not any(line.startswith("push") for line in lines)


@pytest.mark.parametrize(
    "cloud",
    [
        {"voice_stt_providers": ["local", "sarvam"]},
        {"voice_tts_providers": ["sarvam"]},
        {"planner_provider": "openai", "llm_base_url": "https://api.groq.com/openai/v1"},
        {"planner_provider": "ollama", "llm_base_url": "https://ollama.example.com"},
        {"planner_provider": "anthropic", "llm_base_url": ""},
        {"voice_local_url": "https://voice.example.com"},
        {"whatsapp_phone_number_id": "pn", "whatsapp_token": "t"},
        {"telephony_provider": "twilio"},
        {"telephony_provider": "exotel"},
    ],
)
def test_the_local_profile_refuses_to_start_with_a_cloud_provider(cloud: dict[str, object]) -> None:
    with pytest.raises(CloudProviderError):
        self_check(_s(**cloud))
    # The same configuration is fine in the cloud profile (just listed).
    assert self_check(_s(kural_profile="cloud", **cloud))


def test_cloud_profile_lists_push_as_cloud() -> None:
    kinds = {p.kind: p.cloud for p in active_providers(_s(kural_profile="cloud"))}
    assert kinds["push"] is True


@pytest.fixture
def local_profile(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("KURAL_PROFILE", "local")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_provider_clients_refuse_public_hosts_before_connecting(local_profile) -> None:  # type: ignore[no-untyped-def]
    sent: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(str(r.url))
        return httpx.Response(200, json={})

    async with egress_client(transport=httpx.MockTransport(handler)) as c:
        assert (await c.get("http://voice-local:8090/health")).status_code == 200
        with pytest.raises(CloudCallBlockedError):
            await c.post("https://api.sarvam.ai/speech-to-text")
    assert sent == ["http://voice-local:8090/health"]


async def test_cloud_adapters_fail_loudly_when_called_in_the_local_profile(local_profile) -> None:  # type: ignore[no-untyped-def]
    sent: list[str] = []
    transport = httpx.MockTransport(lambda r: (sent.append(str(r.url)), httpx.Response(200))[1])
    with pytest.raises(CloudCallBlockedError):
        await SarvamSTT("https://api.sarvam.ai", "k", "m", transport=transport).transcribe(
            b"x", "ta", "audio/wav"
        )
    with pytest.raises(CloudCallBlockedError):
        await OpenAICompatLLM(
            "https://api.groq.com/openai/v1", "k", "m", transport=transport
        ).call_tool("s", "u", ToolSpec("propose", "x", {"type": "object"}))
    assert sent == []


def test_the_api_refuses_to_start_in_the_local_profile_with_a_cloud_provider() -> None:
    from kural.api.app import create_app

    with pytest.raises(CloudProviderError):
        create_app(_s(voice_stt_providers=["sarvam"]))


def test_the_network_harness_records_and_refuses_outside_attempts() -> None:
    with blocked_network() as seen:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with pytest.raises(ConnectionRefusedError):
            s.connect(("192.0.2.1", 80))  # TEST-NET-1: never routed
        s.close()
        with pytest.raises(socket.gaierror):
            socket.getaddrinfo("api.sarvam.ai", 443)
        socket.getaddrinfo("localhost", 80)  # local names still resolve
    assert seen.connects == ["192.0.2.1"] and seen.lookups == ["api.sarvam.ai"]
