"""A fake channel for tests and evals: records everything sent, delivers nothing.

Its capabilities are configurable so one fake can stand in for WhatsApp (no secure
input) or a phone line (DTMF secure input) in the per-channel guarantee tests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from kural.channels.base import Lang
from kural.contracts.channel import Capabilities, ChannelMessage, ChannelName

SentKind = Literal["text", "audio", "confirm", "secret"]


@dataclass(frozen=True)
class Sent:
    ref: str
    kind: SentKind
    text: str
    lang: Lang | None = None


@dataclass
class FakeChannel:
    name: ChannelName = "whatsapp"
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            audio_in=True,
            audio_out=False,
            dtmf=False,
            rich_buttons=True,
            secure_input=False,
            app_links=True,
        )
    )
    outbox: list[Sent] = field(default_factory=list)

    async def receive(self, payload: bytes) -> list[ChannelMessage]:
        data = json.loads(payload)
        items = data if isinstance(data, list) else [data]
        return [ChannelMessage.model_validate({"channel": self.name, **m}) for m in items]

    async def send_text(self, ref: str, text: str, lang: Lang) -> None:
        self.outbox.append(Sent(ref, "text", text, lang))

    async def send_audio(self, ref: str, audio: bytes, content_type: str) -> None:
        self.outbox.append(Sent(ref, "audio", f"<{content_type} {len(audio)} bytes>"))

    async def request_confirmation(self, ref: str, read_back: str, lang: Lang) -> None:
        self.outbox.append(Sent(ref, "confirm", read_back, lang))

    async def request_secret(self, ref: str, label: str, lang: Lang) -> None:
        if not self.capabilities.secure_input:
            # The session must never ask for a secret on a channel without secure input.
            raise AssertionError("secret requested on a channel without secure input")
        self.outbox.append(Sent(ref, "secret", label, lang))

    def texts(self) -> list[str]:
        return [m.text for m in self.outbox]


def whatsapp_like() -> FakeChannel:
    return FakeChannel()


def phone_like() -> FakeChannel:
    return FakeChannel(
        name="phone",
        capabilities=Capabilities(
            audio_in=True, audio_out=True, dtmf=True, rich_buttons=False, secure_input=True
        ),
    )
