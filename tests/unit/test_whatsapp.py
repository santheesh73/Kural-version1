"""WhatsApp channel units: webhook signature and parsing, media limits and transcoding,
the 24-hour window and templates, buttons, and link codes (docs/channels.md)."""

from __future__ import annotations

import hashlib
import hmac
import json
import shutil
import subprocess
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from kural.channels.whatsapp import media
from kural.channels.whatsapp.adapter import UPDATE_TEMPLATE, WhatsAppAdapter
from kural.channels.whatsapp.webhook import parse, verify_signature
from kural.conversation.linking import looks_like_code
from kural.voice.fakes import silent_wav

SECRET = "app-secret-for-tests"


def _sig(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _delivery(*messages: dict[str, Any], statuses: bool = False) -> bytes:
    value: dict[str, Any] = {"messaging_product": "whatsapp", "messages": list(messages)}
    if statuses:
        value = {"statuses": [{"id": "wamid.s", "status": "read"}]}
    return json.dumps(
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": value}]}]}
    ).encode()


def _msg(typ: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": "wamid.1",
        "from": "919876543210",
        "timestamp": "1765000000",
        "type": typ,
        **extra,
    }


# ------------------------------------------------------------------ signature


def test_signature_checks() -> None:
    body = _delivery(_msg("text", text={"body": "hi"}))
    assert verify_signature(SECRET, body, _sig(body))
    assert not verify_signature(SECRET, body, _sig(body, "other"))
    assert not verify_signature(SECRET, body + b" ", _sig(body))  # body changed
    assert not verify_signature(SECRET, body, None)
    assert not verify_signature(SECRET, body, _sig(body).removeprefix("sha256="))
    # No secret configured: nothing can be verified, so nothing is accepted.
    assert not verify_signature("", body, _sig(body, ""))


# ------------------------------------------------------------------ parsing


def test_parse_kinds() -> None:
    [text] = parse(_delivery(_msg("text", text={"body": "my bill"})))
    assert (text.kind, text.text, text.wa_id) == ("text", "my bill", "919876543210")
    assert text.sent_at == datetime.fromtimestamp(1765000000, tz=UTC)
    [audio] = parse(_delivery(_msg("audio", audio={"id": "m1", "mime_type": "audio/ogg"})))
    assert (audio.kind, audio.media_id) == ("audio", "m1")
    [img] = parse(_delivery(_msg("image", image={"id": "m2", "mime_type": "image/jpeg"})))
    assert img.kind == "media"
    [sticker] = parse(_delivery(_msg("sticker", sticker={"id": "m3"})))
    assert sticker.kind == "unsupported"


def test_only_kurals_own_button_ids_count() -> None:
    def button(bid: str) -> list[Any]:
        return parse(
            _delivery(_msg("interactive", interactive={"button_reply": {"id": bid, "title": "x"}}))
        )

    assert [m.button for m in button("kural_yes")] == ["yes"]
    assert [m.button for m in button("kural_no")] == ["no"]
    # A forged reply id carries nothing into the matcher.
    assert button("approve_payment") == []


def test_parse_ignores_statuses_and_junk() -> None:
    assert parse(_delivery(statuses=True)) == []
    assert parse(b"not json") == []
    assert parse(json.dumps({"object": "page", "entry": []}).encode()) == []
    bad_from = _msg("text", text={"body": "x"})
    bad_from["from"] = "+91 98765"
    assert parse(_delivery(bad_from)) == []
    long = parse(_delivery(_msg("text", text={"body": "a" * 5000})))
    assert len(long[0].text or "") == 500


# ------------------------------------------------------------------ media


def test_sniff_audio() -> None:
    assert media.sniff_audio(b"OggS\x00rest") == "audio/ogg"
    assert media.sniff_audio(b"#!AMR\n") == "audio/amr"
    assert media.sniff_audio(b"ID3\x04") == "audio/mpeg"
    assert media.sniff_audio(b"\x00\x00\x00\x18ftypM4A ") == "audio/mp4"
    # Declared MIME types are never trusted: a PDF or script is not audio.
    assert media.sniff_audio(b"%PDF-1.7") is None
    assert media.sniff_audio(b"#!/bin/sh\n") is None


needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def _ogg(seconds: float = 0.5) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=f=440:d={seconds}",
         "-c:a", "libopus", "-f", "ogg", "pipe:1"],
        capture_output=True,
        check=True,
    ).stdout  # fmt: skip


@needs_ffmpeg
async def test_voice_note_round_trip() -> None:
    wav = await media.to_wav(_ogg())
    assert wav.content_type == "audio/wav" and wav.data.startswith(b"RIFF")
    note = await media.to_voice_note(silent_wav())
    assert note.content_type == "audio/ogg" and note.data.startswith(b"OggS")


@needs_ffmpeg
async def test_undecodable_audio_is_refused() -> None:
    with pytest.raises(media.MediaError):
        await media.to_wav(b"OggS" + b"\x00garbage" * 50)
    with pytest.raises(media.MediaError):
        await media.to_wav(b"%PDF-1.7 not audio")


async def test_download_limits() -> None:
    big = b"x" * 5000

    def graph(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/lies"):
            return httpx.Response(200, json={"url": "https://cdn.test/f", "file_size": 10})
        if req.url.path.endswith("/huge"):
            return httpx.Response(200, json={"url": "https://cdn.test/f", "file_size": 10**9})
        if req.url.path.endswith("/plain"):
            return httpx.Response(200, json={"url": "http://cdn.test/f"})
        return httpx.Response(200, content=big)

    c = httpx.AsyncClient(transport=httpx.MockTransport(graph))
    for media_id, why in (("huge", "too large"), ("lies", "too large"), ("plain", "url")):
        with pytest.raises(media.MediaError, match=why):
            await media.download(c, "https://graph.test/v21.0", "tok", media_id, 1000)
    with pytest.raises(media.MediaError, match="bad media id"):
        await media.download(c, "https://graph.test/v21.0", "tok", "../me", 1000)


# ------------------------------------------------------------------ adapter


class _Redis:
    """Just the commands the adapter uses."""

    def __init__(self) -> None:
        self.d: dict[str, Any] = {}

    async def set(self, k: str, v: Any, ex: int | None = None, nx: bool = False) -> bool:
        if nx and k in self.d:
            return False
        self.d[k] = v
        return True

    async def exists(self, k: str) -> int:
        return int(k in self.d)

    async def delete(self, k: str) -> int:
        return int(self.d.pop(k, None) is not None)


def _adapter() -> tuple[WhatsAppAdapter, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def graph(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/messages"):
            sent.append(json.loads(req.content))
            return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})
        if req.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "media-1"})
        return httpx.Response(404)

    a = WhatsAppAdapter(
        phone_number_id="pn1",
        token="tok",
        base_url="https://graph.test/v21.0",
        redis=_Redis(),  # type: ignore[arg-type]
        pepper="p" * 32,
        client=httpx.AsyncClient(transport=httpx.MockTransport(graph)),
    )
    return a, sent


async def test_window_open_sends_session_messages() -> None:
    a, sent = _adapter()
    await a.open_window("919876543210")
    await a.send_text("919876543210", "your bill is ready", "en")
    assert sent[-1]["type"] == "text" and sent[-1]["text"]["body"] == "your bill is ready"
    assert sent[-1]["text"]["preview_url"] is False


async def test_window_closed_sends_one_content_free_template() -> None:
    a, sent = _adapter()
    await a.send_text("919876543210", "your bill is 1234.50", "ta")
    await a.send_text("919876543210", "and another thing", "ta")
    await a.request_confirmation("919876543210", "read-back", "ta")
    await a.send_audio("919876543210", silent_wav(), "audio/wav")
    assert len(sent) == 1
    assert sent[0]["type"] == "template"
    assert sent[0]["template"] == {"name": UPDATE_TEMPLATE, "language": {"code": "ta"}}
    assert "1234" not in json.dumps(sent)  # no content leaves outside the window
    # The user writes back: the window reopens, and a later closing sends a new template.
    await a.open_window("919876543210")
    await a.send_text("919876543210", "hello again", "ta")
    assert sent[-1]["type"] == "text"


async def test_confirmation_buttons_use_fixed_ids() -> None:
    a, sent = _adapter()
    await a.open_window("919876543210")
    await a.request_confirmation("919876543210", "Pay 1234.50 to ending 9012?", "ta")
    buttons = sent[-1]["interactive"]["action"]["buttons"]
    assert [b["reply"]["id"] for b in buttons] == ["kural_yes", "kural_no"]
    assert [b["reply"]["title"] for b in buttons] == ["ஆம்", "இல்லை"]


async def test_whatsapp_has_no_secure_input() -> None:
    a, _ = _adapter()
    assert a.capabilities.secure_input is False and a.capabilities.app_links is True
    with pytest.raises(RuntimeError):
        await a.request_secret("919876543210", "PIN", "en")


@needs_ffmpeg
async def test_voice_note_is_uploaded_then_sent() -> None:
    a, sent = _adapter()
    await a.open_window("919876543210")
    await a.send_audio("919876543210", silent_wav(), "audio/wav")
    assert sent[-1] == {
        "messaging_product": "whatsapp",
        "to": "919876543210",
        "type": "audio",
        "audio": {"id": "media-1"},
    }


# ------------------------------------------------------------------ link codes


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("482193", "482193"),
        ("  482193 ", "482193"),
        ("code: 482193", "482193"),
        ("௪௮௨௧௯௩", "482193"),
        ("48219", None),
        ("4821930", None),
        ("482 193", None),
        ("my bill number is 482193 please check the amount for this month", None),
        (None, None),
    ],
)
def test_link_code_shape(text: str | None, code: str | None) -> None:
    assert looks_like_code(text) == code
