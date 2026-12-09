"""The PWA channel. Its transport is the v1 REST + WebSocket API (kural.api.routers.runs),
which calls kural.conversation.engine directly; this module only states what it can do.

The PWA is the one channel with a passkey-authenticated session and a secure secret
form, so it is where other channels send the user for confirming writes (when their
assurance is too low) and for typing secrets.
"""

from __future__ import annotations

from kural.contracts.channel import Capabilities

CAPABILITIES = Capabilities(
    audio_in=True, audio_out=True, dtmf=False, rich_buttons=True, secure_input=True
)
