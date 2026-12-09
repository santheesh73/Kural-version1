"""The phone call as a ``ChannelAdapter``: everything Kural says becomes call audio.

``send_text`` is silent (there is no screen); the session's ``deliver`` synthesises each
reply with TTS and calls ``send_audio``, which queues 20 ms μ-law frames. The call loop
(``kural.conversation.call``) plays the queue at real time and empties it on barge-in.

Secure input is DTMF, and only when the provider keeps digits out of recordings and
transcripts and the deployment enabled phone secrets (D4). Otherwise the session sends
secret steps to the PWA or the helper.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from kural.channels.base import Lang
from kural.channels.phone.audio import tts_to_frames
from kural.contracts.channel import Capabilities, ChannelMessage, ChannelName


def capabilities(secure_dtmf: bool) -> Capabilities:
    return Capabilities(
        audio_in=True,
        audio_out=True,
        dtmf=True,
        rich_buttons=False,
        secure_input=secure_dtmf,
        app_links=False,
    )


@dataclass
class PhoneAdapter:
    capabilities: Capabilities
    name: ChannelName = "phone"
    frames: asyncio.Queue[bytes] = field(default_factory=asyncio.Queue)

    async def receive(self, payload: bytes) -> list[ChannelMessage]:
        return []  # the call loop builds messages from frames itself

    async def send_text(self, ref: str, text: str, lang: Lang) -> None:
        return None

    async def send_audio(self, ref: str, audio: bytes, content_type: str) -> None:
        for f in tts_to_frames(audio):
            self.frames.put_nowait(f)

    async def request_confirmation(self, ref: str, read_back: str, lang: Lang) -> None:
        return None  # spoken by deliver(), with the "press 1 / press 2" hint

    async def request_secret(self, ref: str, label: str, lang: Lang) -> None:
        if not self.capabilities.secure_input:
            raise RuntimeError("phone secrets are disabled (D4)")

    def playing(self) -> bool:
        return not self.frames.empty()

    def clear(self) -> None:
        """Barge-in: drop everything not yet played."""
        while not self.frames.empty():
            self.frames.get_nowait()
