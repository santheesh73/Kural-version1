"""Outbound WhatsApp messages through the Cloud API.

* Replies go out as session messages while WhatsApp's 24-hour customer-service window
  is open (the window is re-opened by every inbound message: ``open_window``). After it
  closes, only an approved template may be sent, so Kural sends ``kural_update_ready``
  (no content) once, and the user hears the update with "repeat" when they write back.
* Every reply is text plus a TTS voice note (``send_audio``).
* Yes/No questions get interactive buttons. A button press comes back as the word
  "yes"/"no" and goes through the deterministic matcher and the Guard token flow like a
  spoken answer (kural.conversation.session); the button is never a token.
* There is no secure input on WhatsApp: ``request_secret`` refuses. Secret steps send
  the user to the PWA (kural.conversation.app_link) or their helper.
* Failures are logged by HTTP status only: provider responses can echo the number.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx
from redis.asyncio import Redis

from kural.channels.base import Lang
from kural.channels.identity import ref_hash
from kural.channels.whatsapp import media
from kural.channels.whatsapp.webhook import parse
from kural.contracts.channel import Capabilities, ChannelMessage, ChannelName
from kural.core.profile import egress_client

log = logging.getLogger("kural.channels.whatsapp")

CAPABILITIES = Capabilities(
    audio_in=True,
    audio_out=True,
    dtmf=False,
    rich_buttons=True,
    secure_input=False,
    app_links=True,
)
# Meta's window is 24 h from the user's last message; close it a little early so a
# reply sent at the edge isn't rejected.
WINDOW_S = 24 * 3600 - 300
UPDATE_TEMPLATE = "kural_update_ready"
_BUTTONS: dict[Lang, tuple[str, str]] = {"ta": ("ஆம்", "இல்லை"), "en": ("Yes", "No")}


def _window_key(ref_h: str) -> str:
    return f"wa:window:{ref_h}"


@dataclass
class WhatsAppAdapter:
    phone_number_id: str
    token: str
    base_url: str
    redis: Redis
    pepper: str
    media_max_bytes: int = 2_000_000
    timeout_s: float = 10.0
    client: httpx.AsyncClient | None = None
    name: ChannelName = "whatsapp"
    capabilities: Capabilities = field(default_factory=lambda: CAPABILITIES)

    def _http(self) -> httpx.AsyncClient:
        if self.client is None:
            self.client = egress_client(timeout=self.timeout_s, follow_redirects=False)
        return self.client

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _ref_h(self, ref: str) -> str:
        return ref_hash(self.pepper, "whatsapp", ref)

    async def open_window(self, ref: str) -> None:
        await self.redis.set(_window_key(self._ref_h(ref)), 1, ex=WINDOW_S)
        await self.redis.delete(f"wa:tmpl:{self._ref_h(ref)}")

    async def in_window(self, ref: str) -> bool:
        return bool(await self.redis.exists(_window_key(self._ref_h(ref))))

    async def receive(self, payload: bytes) -> list[ChannelMessage]:
        # The webhook route parses deliveries itself (it needs ids and media refs);
        # this exists for the ChannelAdapter protocol and returns typed text only.
        return [
            ChannelMessage(
                channel="whatsapp",
                channel_user_ref=m.wa_id,
                kind="text",
                text=m.text,
                received_at=m.sent_at,
            )
            for m in parse(payload)
            if m.kind == "text" and m.text
        ]

    async def _post(self, body: dict[str, Any]) -> bool:
        try:
            r = await self._http().post(
                f"{self.base_url}/{self.phone_number_id}/messages", headers=self._auth(), json=body
            )
        except httpx.HTTPError:
            log.warning("whatsapp send failed (transport)")
            return False
        if r.status_code >= 300:
            log.warning("whatsapp send failed: HTTP %s", r.status_code)
            return False
        return True

    async def _outside_window(self, ref: str, lang: Lang) -> bool:
        """True if the window is closed (and the content-free template was handled)."""
        if await self.in_window(ref):
            return False
        # One template per closed window, however many replies were due.
        if await self.redis.set(f"wa:tmpl:{self._ref_h(ref)}", 1, nx=True, ex=WINDOW_S):
            await self._post(
                {
                    "messaging_product": "whatsapp",
                    "to": ref,
                    "type": "template",
                    "template": {"name": UPDATE_TEMPLATE, "language": {"code": lang}},
                }
            )
        return True

    async def send_template(self, ref: str, name: str, lang: Lang, params: list[str]) -> bool:
        """An approved template (outside the window). Parameters are plain text."""
        return await self._post(
            {
                "messaging_product": "whatsapp",
                "to": ref,
                "type": "template",
                "template": {
                    "name": name,
                    "language": {"code": lang},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [{"type": "text", "text": p[:1000]} for p in params],
                        }
                    ],
                },
            }
        )

    async def send_reminder(self, ref: str, text: str, lang: Lang) -> bool:
        """Session text inside the window (True if it went); the caller sends the
        reminder template otherwise."""
        if not await self.in_window(ref):
            return False
        return await self._post(
            {
                "messaging_product": "whatsapp",
                "to": ref,
                "type": "text",
                "text": {"body": text[:4096], "preview_url": False},
            }
        )

    async def send_text(self, ref: str, text: str, lang: Lang) -> None:
        if await self._outside_window(ref, lang):
            return
        await self._post(
            {
                "messaging_product": "whatsapp",
                "to": ref,
                "type": "text",
                "text": {"body": text[:4096], "preview_url": False},
            }
        )

    async def send_audio(self, ref: str, audio: bytes, content_type: str) -> None:
        if not await self.in_window(ref):
            return
        try:
            note = await media.to_voice_note(audio)
        except media.MediaError:
            # The text already went out; a missing voice note is not worth failing for.
            log.warning("whatsapp voice note: transcode failed")
            return
        try:
            up = await self._http().post(
                f"{self.base_url}/{self.phone_number_id}/media",
                headers=self._auth(),
                data={"messaging_product": "whatsapp", "type": note.content_type},
                files={"file": ("kural.ogg", note.data, note.content_type)},
            )
        except httpx.HTTPError:
            log.warning("whatsapp media upload failed (transport)")
            return
        media_id = up.json().get("id") if up.status_code < 300 else None
        if not isinstance(media_id, str):
            log.warning("whatsapp media upload failed: HTTP %s", up.status_code)
            return
        await self._post(
            {"messaging_product": "whatsapp", "to": ref, "type": "audio", "audio": {"id": media_id}}
        )

    async def request_confirmation(self, ref: str, read_back: str, lang: Lang) -> None:
        if await self._outside_window(ref, lang):
            return
        yes, no = _BUTTONS[lang]
        await self._post(
            {
                "messaging_product": "whatsapp",
                "to": ref,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": read_back[:1024]},
                    "action": {
                        "buttons": [
                            {"type": "reply", "reply": {"id": "kural_yes", "title": yes}},
                            {"type": "reply", "reply": {"id": "kural_no", "title": no}},
                        ]
                    },
                },
            }
        )

    async def request_secret(self, ref: str, label: str, lang: Lang) -> None:
        # Chat history is not a secure path (docs/channels.md). The session never calls
        # this for WhatsApp; refusing here makes a mistake fail loudly in tests.
        raise RuntimeError("WhatsApp has no secure input")

    async def fetch_audio(self, media_id: str) -> bytes:
        return await media.download(
            self._http(), self.base_url, self.token, media_id, self.media_max_bytes
        )

    async def fetch_media(self, media_id: str, max_bytes: int) -> bytes:
        """A photo or PDF for the document reader (its own, larger cap)."""
        return await media.download(self._http(), self.base_url, self.token, media_id, max_bytes)


def msg_hash(msg_id: str) -> str:
    """Provider message ids are stored only hashed (they identify a conversation)."""
    return hashlib.sha256(b"wa-msg:" + msg_id.encode()).hexdigest()
