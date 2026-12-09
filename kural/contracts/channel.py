"""Channel contracts (v2): one conversation engine behind PWA, WhatsApp and phone calls.

A channel only translates input and output. Everything that decides (planner, dialog,
Guard tokens, secrets) is shared, so every v1 guarantee holds on every channel.

Nothing here carries a secret or full personal data:

* ``ChannelMessage.text`` is the user's words for one turn. It is handled in memory and
  never stored; only metadata goes to ``channel_messages``.
* ``channel_user_ref`` is the channel's raw address (a WhatsApp id, a caller number).
  It is kept only as an HMAC (``channel_ref_hash``) at rest.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from kural.contracts.common import Strict

ChannelName = Literal["pwa", "whatsapp", "phone"]
MessageKind = Literal["audio", "text", "dtmf", "media", "button"]
Direction = Literal["in", "out"]
# How strongly the person on the channel is known to be the account holder:
# - session: a passkey/OTP-authenticated PWA session (v1);
# - pin: a phone caller who entered their phone PIN on this call;
# - channel: only the channel address is known (e.g. a linked WhatsApp number). Enough
#   for reads of their own data, never for confirming a write: that goes to the PWA or
#   the helper (docs/v2-plan.md, D3).
Assurance = Literal["session", "pin", "channel"]


class Capabilities(Strict):
    audio_in: bool
    audio_out: bool
    dtmf: bool
    rich_buttons: bool
    # A way to type a secret that never lands in chat history, recordings or
    # transcripts. Without it, secret steps go to the PWA or the helper.
    secure_input: bool


class ChannelMessage(Strict):
    channel: ChannelName
    channel_user_ref: str = Field(min_length=1, max_length=128)
    direction: Direction = "in"
    kind: MessageKind
    # Transcript or typed text for this turn (in memory only, never persisted).
    text: str | None = Field(default=None, max_length=500)
    # button: the button's fixed id; dtmf: the digits pressed.
    button: Literal["yes", "no"] | None = None
    dtmf: str | None = Field(default=None, pattern=r"^[0-9*#]{1,16}$")
    # Encrypted media held with a TTL (voice note, photo): an opaque reference.
    content_ref: str | None = Field(default=None, max_length=128)
    language: Literal["ta", "en", "ml", "te", "kn"] | None = None
    # STT confidence for transcribed audio; None for typed text, buttons and DTMF.
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    received_at: datetime

    @model_validator(mode="after")
    def _payload_matches_kind(self) -> ChannelMessage:
        has = {
            "text": self.text is not None,
            "audio": self.text is not None or self.content_ref is not None,
            "button": self.button is not None,
            "dtmf": self.dtmf is not None,
            "media": self.content_ref is not None,
        }
        if not has[self.kind]:
            raise ValueError(f"{self.kind} message without its payload")
        return self


class ChannelIdentity(Strict):
    user_id: str
    channel: ChannelName
    channel_ref_hash: str
    verified_at: datetime
    verification_method: Literal["link_code", "guardian_assisted"]
    status: Literal["active", "revoked"]
