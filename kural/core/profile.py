"""Local-only mode (v2 Phase 10, docs/local-mode.md).

``KURAL_PROFILE=local`` means no cloud service is ever called: speech, the planner and
OCR run on this machine (or the local network), and the only traffic leaving it is the
browser's, to allow-listed official sites through the egress proxy.

Two layers, so a mistake in one is caught by the other:

1. **Startup self-check** (``self_check``): lists every provider in use and refuses to
   start if any of them is a cloud service. Called by the API and the worker.
2. **Runtime guard** (``egress_client``): every HTTP client a provider adapter makes
   comes from here; in the local profile a request to a public host raises
   ``CloudCallBlockedError`` before a connection is opened. So a cloud adapter that slipped
   past the check still can't send anything.

"Local" hosts are loopback, private and link-local addresses, single-label names
(compose services such as ``ollama`` or ``voice-local``) and ``.local``/``.internal``/
``.lan`` names. Everything else is public.
"""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from kural.core.config import Settings, get_settings

log = logging.getLogger("kural.profile")

_LOCAL_SUFFIXES = (".local", ".internal", ".lan", ".localhost")


class CloudProviderError(RuntimeError):
    """The local profile was asked to start with a cloud provider enabled."""


class CloudCallBlockedError(RuntimeError):
    """A request to a public host was attempted in the local profile."""


def is_local_host(host: str) -> bool:
    h = host.strip("[]").rstrip(".").lower()
    if not h:
        return False
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return h == "localhost" or "." not in h or h.endswith(_LOCAL_SUFFIXES)
    return ip.is_loopback or ip.is_private or ip.is_link_local


def is_local_url(url: str) -> bool:
    return is_local_host(urlsplit(url).hostname or "")


@dataclass(frozen=True)
class Provider:
    kind: str  # planner | stt | tts | ocr | whatsapp | telephony | push
    name: str
    cloud: bool
    where: str  # a host for the operator, never a key

    def line(self) -> str:
        return f"{self.kind}: {self.name} ({'cloud' if self.cloud else 'local'}, {self.where})"


def _host(url: str) -> str:
    return urlsplit(url).hostname or "?"


def active_providers(s: Settings) -> list[Provider]:
    """Every outside service this configuration would use, cloud or not."""
    out: list[Provider] = []
    p = s.planner_provider
    if p == "fake":
        out.append(Provider("planner", "keyword", False, "in process"))
    elif p == "anthropic":
        out.append(
            Provider("planner", p, True, _host(s.llm_base_url or "https://api.anthropic.com"))
        )
    else:
        out.append(Provider("planner", p, not is_local_url(s.llm_base_url), _host(s.llm_base_url)))
    for kind, names in (("stt", s.voice_stt_providers), ("tts", s.voice_tts_providers)):
        for n in names:
            if n == "fake":
                out.append(Provider(kind, n, False, "in process"))
            elif n == "sarvam":
                out.append(Provider(kind, n, True, _host(s.sarvam_base_url)))
            else:
                out.append(
                    Provider(kind, n, not is_local_url(s.voice_local_url), _host(s.voice_local_url))
                )
    out.append(Provider("ocr", "tesseract", False, "in process"))
    if s.whatsapp_phone_number_id and s.whatsapp_token:
        out.append(Provider("whatsapp", "cloud-api", True, _host(s.whatsapp_api_base)))
    if s.telephony_provider in ("twilio", "exotel"):
        out.append(Provider("telephony", s.telephony_provider, True, s.telephony_provider))
    if s.vapid_private_key and s.vapid_public_key and s.kural_profile != "local":
        # Browsers' push services (FCM, Mozilla, Apple) are cloud services, so the local
        # profile never builds a push sender (kural/api/state.py) rather than refusing
        # to start over keys every dev setup has.
        out.append(Provider("push", "web-push", True, "browser push services"))
    return out


def self_check(s: Settings) -> list[str]:
    """Log the providers; in the local profile refuse to start with any cloud one."""
    providers = active_providers(s)
    lines = [pr.line() for pr in providers]
    log.info("profile %s; providers: %s", s.kural_profile, "; ".join(lines))
    if s.kural_profile == "local":
        cloud = [pr.line() for pr in providers if pr.cloud]
        if cloud:
            raise CloudProviderError(
                "KURAL_PROFILE=local but these providers are cloud services: " + "; ".join(cloud)
            )
    return lines


async def _guard(request: httpx.Request) -> None:
    if get_settings().kural_profile == "local" and not is_local_host(request.url.host):
        # Before any connection: the request never leaves the machine.
        raise CloudCallBlockedError(f"local profile: no requests to {request.url.host}")


def egress_client(**kw: Any) -> httpx.AsyncClient:
    """An ``httpx.AsyncClient`` for provider adapters, with the local-profile guard."""
    hooks = dict(kw.pop("event_hooks", None) or {})
    hooks["request"] = [_guard, *hooks.get("request", [])]
    return httpx.AsyncClient(event_hooks=hooks, **kw)
