"""Voice endpoints.

``WS /voice/stream`` — the client streams microphone audio as binary frames and sends
``{"type": "end"}`` at the end of each utterance (push-to-talk release or client VAD).
The server transcribes the utterance (provider chain with fallback), normalises it,
checks for a local command, and replies::

    {"type": "transcript", "text": <normalised>, "confidence": float|null,
     "lang": "ta"|"en", "command": "repeat"|"slower"|"faster"|"spell_out"|"stop"|null}

``{"type": "cancel"}`` drops the buffered audio. On provider failure the reply is
``{"type": "error", "code": "stt_unavailable", "say": {...}}`` and the PWA offers the
text box. Transcripts are per-utterance (not word-by-word partials).

``POST /voice/tts`` — speak Kural's own lines (numbers rewritten for listening).

Privacy: audio is held in memory for one utterance only; audio and transcripts are
never logged, stored, audited or sent anywhere except the configured STT provider.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import Field

from kural.api.deps import CurrentUser, current_user, get_state, user_from_token
from kural.api.state import AppState
from kural.contracts.common import Bilingual, Strict
from kural.core.spend import spending_as
from kural.voice.commands import detect
from kural.voice.interfaces import MAX_AUDIO_BYTES, MAX_TTS_CHARS, VoiceError
from kural.voice.normalise import normalise
from kural.voice.numbers import prepare_for_speech

router = APIRouter(prefix="/voice")

STT_DOWN = Bilingual(
    ta="மன்னிக்கவும், இப்போது குரலைக் கேட்க முடியவில்லை. தட்டச்சு செய்யலாம்.",
    en="Sorry, I can't hear right now. You can type instead.",
)
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/wav", "audio/mp4", "audio/mpeg")
WS_IDLE_S = 120.0


class TtsRequest(Strict):
    text: str = Field(min_length=1, max_length=MAX_TTS_CHARS)
    lang: Literal["ta", "en"] = "ta"
    rate: float = Field(default=1.0, ge=0.5, le=1.5)
    spell_out: bool = False


async def _quota(st: AppState, user_id: str, kind: str, limit: int) -> bool:
    return await st.limiter.hit(f"voice:{kind}:{user_id}", limit=limit, window_s=60)


@router.post(
    "/tts",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {}}, "description": "WAV audio"}},
)
async def tts(
    body: TtsRequest,
    u: CurrentUser = Depends(current_user),
    st: AppState = Depends(get_state),
) -> Response:
    if not await _quota(st, str(u.id), "tts", st.settings.voice_tts_per_min):
        raise HTTPException(429, "too many requests")
    text = prepare_for_speech(body.text, body.lang, spell_out=body.spell_out)
    try:
        with spending_as(str(u.id)):
            speech = await st.tts.synthesize(text[: MAX_TTS_CHARS * 4], body.lang, body.rate)
    except VoiceError as e:
        raise HTTPException(503, "speech unavailable") from e
    # no-store: the audio is the user's own data read aloud.
    return Response(
        speech.audio, media_type=speech.content_type, headers={"cache-control": "no-store"}
    )


@router.websocket("/stream")
async def stream(ws: WebSocket) -> None:
    st: AppState = ws.app.state.kural
    # Same auth as the run events socket: token in the subprotocol, never the URL.
    protos = [p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",")]
    token = protos[1] if len(protos) == 2 and protos[0] == "kural.bearer" else ""
    try:
        user = await user_from_token(st, token)
    except HTTPException:
        await ws.close(code=4401)
        return
    lang_q = ws.query_params.get("lang", "ta")
    lang: Literal["ta", "en"] = "en" if lang_q == "en" else "ta"
    ctype = ws.query_params.get("type", "audio/webm")
    if ctype not in AUDIO_TYPES:
        await ws.close(code=4415)
        return
    await ws.accept(subprotocol="kural.bearer")
    buf = bytearray()
    try:
        while True:
            msg = await asyncio.wait_for(ws.receive(), WS_IDLE_S)
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                buf += msg["bytes"]
                if len(buf) > MAX_AUDIO_BYTES:
                    buf.clear()
                    await ws.send_json({"type": "error", "code": "too_long"})
                continue
            try:
                ctl = json.loads(msg.get("text") or "{}")
            except ValueError:
                continue
            if ctl.get("type") == "cancel":
                buf.clear()
            elif ctl.get("type") == "end":
                await _utterance(st, ws, str(user.id), bytes(buf), lang, ctype)
                buf.clear()
    except (WebSocketDisconnect, TimeoutError):
        pass
    finally:
        buf.clear()
        with contextlib.suppress(RuntimeError):
            await ws.close()


async def _utterance(
    st: AppState, ws: WebSocket, user_id: str, audio: bytes, lang: Literal["ta", "en"], ctype: str
) -> None:
    if not audio:
        await ws.send_json(
            {
                "type": "transcript",
                "text": "",
                "confidence": None,
                "lang": lang,
                "command": None,
                "silence": True,
            }
        )
        return
    if not await _quota(st, user_id, "stt", st.settings.voice_stt_per_min):
        await ws.send_json({"type": "error", "code": "rate_limited"})
        return
    try:
        with spending_as(user_id):
            tr = await st.stt.transcribe(audio, lang, ctype)
    except (VoiceError, ValueError):
        await ws.send_json(
            {"type": "error", "code": "stt_unavailable", "say": STT_DOWN.model_dump()}
        )
        return
    text = normalise(tr.text)
    await ws.send_json(
        {
            "type": "transcript",
            "text": text,
            "confidence": tr.confidence,
            "lang": tr.lang,
            "command": detect(text),
            "silence": not text,
        }
    )
