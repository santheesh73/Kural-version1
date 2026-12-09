"""The adapter every channel implements, and what Kural can send through it."""

from __future__ import annotations

from typing import Literal, Protocol

from kural.contracts.channel import Capabilities, ChannelMessage, ChannelName

Lang = Literal["ta", "en"]


class ChannelAdapter(Protocol):
    """One channel's input/output. Implementations hold provider credentials only.

    ``receive`` turns a provider delivery (already authenticated by the webhook layer)
    into messages; it never interprets them. The ``send_*``/``request_*`` methods only
    deliver text Kural already decided to say.
    """

    name: ChannelName
    capabilities: Capabilities

    async def receive(self, payload: bytes) -> list[ChannelMessage]: ...

    async def send_text(self, ref: str, text: str, lang: Lang) -> None: ...

    async def send_audio(self, ref: str, audio: bytes, content_type: str) -> None: ...

    # A yes/no question about values the Guard read back. Buttons or DTMF are only a
    # convenience: the answer still goes through the deterministic matcher and the
    # Guard's token flow (kural.conversation.session).
    async def request_confirmation(self, ref: str, read_back: str, lang: Lang) -> None: ...

    # Ask for a secret on the channel's secure input (phone DTMF). Called only when
    # ``capabilities.secure_input`` is true; otherwise the session sends the user to
    # the PWA or their helper instead.
    async def request_secret(self, ref: str, label: str, lang: Lang) -> None: ...
