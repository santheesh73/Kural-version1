"""Inbound WhatsApp webhooks: signature check and parsing into plain records.

Meta signs every delivery with ``X-Hub-Signature-256: sha256=<hex HMAC of the raw body
with the app secret>``. Anything unsigned or wrongly signed is rejected before it is
parsed, so an attacker who knows the URL can't inject messages for a linked number.

Replays are handled one layer up (``kural.conversation.inbound``): every message id is
remembered, and a message older than ``whatsapp_max_message_age_s`` is not acted on.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

InboundKind = Literal["text", "audio", "button", "media", "unsupported"]

# The fixed ids Kural gives its own interactive buttons. Any other id is ignored, so a
# forged button payload can't carry arbitrary text into the matcher.
BUTTON_IDS: dict[str, Literal["yes", "no"]] = {"kural_yes": "yes", "kural_no": "no"}


@dataclass(frozen=True)
class Inbound:
    msg_id: str
    wa_id: str
    kind: InboundKind
    sent_at: datetime
    text: str | None = None
    button: Literal["yes", "no"] | None = None
    media_id: str | None = None
    mime: str | None = None


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Constant-time check of ``X-Hub-Signature-256``. No secret configured = reject."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.removeprefix("sha256=").strip().lower())


def _sent_at(m: dict[str, Any]) -> datetime:
    try:
        return datetime.fromtimestamp(int(m.get("timestamp", "0")), tz=UTC)
    except (TypeError, ValueError):
        return datetime.fromtimestamp(0, tz=UTC)


def _one(m: dict[str, Any]) -> Inbound | None:
    msg_id, wa_id, typ = m.get("id"), m.get("from"), m.get("type")
    if not isinstance(msg_id, str) or not isinstance(wa_id, str) or not wa_id.isdigit():
        return None

    def inbound(kind: InboundKind, **kw: Any) -> Inbound:
        return Inbound(msg_id=msg_id[:128], wa_id=wa_id, kind=kind, sent_at=_sent_at(m), **kw)

    if typ == "text":
        body = (m.get("text") or {}).get("body")
        if isinstance(body, str) and body.strip():
            return inbound("text", text=body[:500])
        return None
    if typ == "audio":
        audio = m.get("audio") or {}
        if isinstance(audio.get("id"), str):
            return inbound("audio", media_id=audio["id"], mime=audio.get("mime_type"))
        return None
    if typ == "interactive":
        reply = (m.get("interactive") or {}).get("button_reply") or {}
        button = BUTTON_IDS.get(str(reply.get("id", "")))
        return inbound("button", button=button) if button else None
    if typ in ("image", "document"):
        item = m.get(typ) or {}
        if isinstance(item.get("id"), str):
            return inbound("media", media_id=item["id"], mime=item.get("mime_type"))
        return None
    # Stickers, locations, contacts, reactions, video: politely not understood.
    return inbound("unsupported")


def parse(body: bytes) -> list[Inbound]:
    """Messages in one delivery. Status callbacks (sent/delivered/read) carry no input."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return []
    if not isinstance(data, dict) or data.get("object") != "whatsapp_business_account":
        return []
    out: list[Inbound] = []
    for entry in data.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            for m in value.get("messages") or []:
                if isinstance(m, dict) and (one := _one(m)) is not None:
                    out.append(one)
    return out
