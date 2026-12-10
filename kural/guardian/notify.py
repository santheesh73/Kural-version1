"""Messages to the helper (guardian): WhatsApp Cloud API templates, Web Push, or a fake.

What may be sent: pairing OTPs, approval/secret-entry LINKS, and short masked summaries
(skill title + values as last 4). Never a full value, never a secret, never a token.
Links point at the PWA with the token in the URL *fragment*, so it never reaches a
server log or a Referer header.

Delivery is best-effort and never blocks the Guard: a failed send leaves the request
pending; it simply expires (fail closed — nothing irreversible happens).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Literal, Protocol

import httpx

from kural.contracts.common import Bilingual
from kural.core.profile import egress_client
from kural.guardian.webpush import (
    PushError,
    Subscription,
    encrypt,
    vapid_header,
    vapid_private_key,
)

log = logging.getLogger(__name__)

Kind = Literal["pair_otp", "paired", "approval", "secret", "removed", "pin_locked", "reminder"]
Lang = Literal["ta", "en"]


@dataclass(frozen=True)
class Message:
    kind: Kind
    lang: Lang
    # Masked, human-readable summary (e.g. "Pay electricity bill. ending in 9 0 1 2").
    summary: Bilingual | None = None
    link: str | None = None
    code: str | None = None  # pairing OTP only

    def text(self) -> str:
        """Plain text for push notifications (same wording as the WhatsApp templates)."""
        s = (
            self.summary.ta
            if self.summary and self.lang == "ta"
            else (self.summary.en if self.summary else "")
        )
        return {
            "pair_otp": f"Kural: {self.code}",
            "paired": s,
            "approval": s,
            "secret": s,
            "removed": s,
            "pin_locked": s,
            "reminder": s,
        }[self.kind]


@dataclass(frozen=True)
class Contact:
    """Where a helper is reached. Built from decrypted guardian fields, never stored."""

    phone: str | None = None
    push: Subscription | None = None


class Notifier(Protocol):
    async def send(self, to: Contact, msg: Message) -> bool: ...


@dataclass
class FakeNotifier:
    """Dev/test: keeps messages in memory (dev-only outbox endpoint reads them)."""

    sent: list[tuple[Contact, Message]] = field(default_factory=list)

    async def send(self, to: Contact, msg: Message) -> bool:
        self.sent.append((to, msg))
        del self.sent[:-50]
        return True


# WhatsApp template per message kind. Templates must be approved in Meta Business
# Manager with these names and body parameters ({{1}}, {{2}}); see docs/guardian.md.
TEMPLATES: dict[Kind, str] = {
    "pair_otp": "kural_helper_code",
    "paired": "kural_helper_paired",
    "approval": "kural_approval_request",
    "secret": "kural_secret_request",
    "removed": "kural_helper_removed",
    "pin_locked": "kural_pin_locked",
    "reminder": "kural_reminder",
}


@dataclass
class WhatsAppNotifier:
    phone_number_id: str
    token: str
    base_url: str = "https://graph.facebook.com/v21.0"
    timeout_s: float = 10.0
    client: httpx.AsyncClient | None = None

    def _params(self, msg: Message) -> list[str]:
        summary = (msg.summary.ta if msg.lang == "ta" else msg.summary.en) if msg.summary else ""
        if msg.kind == "pair_otp":
            return [msg.code or ""]
        if msg.kind in ("approval", "secret"):
            return [summary, msg.link or ""]
        return [summary]

    async def send(self, to: Contact, msg: Message) -> bool:
        if not to.phone:
            return False
        body = {
            "messaging_product": "whatsapp",
            "to": to.phone.lstrip("+"),
            "type": "template",
            "template": {
                "name": TEMPLATES[msg.kind],
                "language": {"code": msg.lang},
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": p} for p in self._params(msg)],
                    }
                ],
            },
        }
        c = self.client or egress_client(timeout=self.timeout_s, follow_redirects=False)
        try:
            r = await c.post(
                f"{self.base_url}/{self.phone_number_id}/messages",
                headers={"Authorization": f"Bearer {self.token}"},
                json=body,
            )
        except httpx.HTTPError:
            log.warning("whatsapp send failed (transport)")
            return False
        finally:
            if self.client is None:
                await c.aclose()
        if r.status_code >= 300:
            # Status only: the response can echo the phone number.
            log.warning("whatsapp send failed: HTTP %s", r.status_code)
            return False
        return True


@dataclass
class WebPushNotifier:
    vapid_private: str
    vapid_public: str
    subject: str
    ttl_s: int = 300  # matches the 5-minute link lifetime
    timeout_s: float = 10.0
    client: httpx.AsyncClient | None = None

    async def send(self, to: Contact, msg: Message) -> bool:
        if to.push is None:
            return False
        payload = json.dumps(
            {"kind": msg.kind, "title": "Kural", "body": msg.text(), "link": msg.link},
            ensure_ascii=False,
        ).encode()
        try:
            body = encrypt(to.push, payload)
            auth = vapid_header(
                vapid_private_key(self.vapid_private),
                self.vapid_public,
                to.push.endpoint,
                self.subject,
            )
        except (PushError, ValueError):
            log.warning("web push: could not build message")
            return False
        c = self.client or egress_client(timeout=self.timeout_s, follow_redirects=False)
        try:
            r = await c.post(
                to.push.endpoint,
                content=body,
                headers={
                    "Authorization": auth,
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": str(self.ttl_s),
                    "Urgency": "high",
                },
            )
        except httpx.HTTPError:
            log.warning("web push send failed (transport)")
            return False
        finally:
            if self.client is None:
                await c.aclose()
        if r.status_code >= 300:
            log.warning("web push send failed: HTTP %s", r.status_code)
            return False
        return True


@dataclass
class RoutingNotifier:
    """Web Push first (works without Meta credentials), WhatsApp as fallback. Pairing
    OTPs go by WhatsApp only: they prove the helper controls that phone number."""

    push: Notifier | None
    whatsapp: Notifier | None

    async def send(self, to: Contact, msg: Message) -> bool:
        if msg.kind != "pair_otp" and self.push and to.push and await self.push.send(to, msg):
            return True
        if self.whatsapp and to.phone:
            return await self.whatsapp.send(to, msg)
        return False
