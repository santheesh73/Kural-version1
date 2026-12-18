"""Phase 5: WS /voice/stream (fake STT), POST /voice/tts, and spoken confirmation
without a provider confidence score (two yeses required)."""

from __future__ import annotations

from typing import Any

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.integration.conftest import submissions, wait_for
from tests.integration.test_slice import _submit_until_confirm

pytestmark = pytest.mark.integration


def _ws(client: Any, auth: dict[str, str], query: str = "lang=ta&type=audio/webm") -> Any:
    tok = auth["Authorization"].split()[1]
    return client.websocket_connect(f"/voice/stream?{query}", subprotocols=["kural.bearer", tok])


def _say(ws: Any, text: str, chunks: int = 3) -> dict[str, Any]:
    data = text.encode()
    step = max(1, len(data) // chunks)
    for i in range(0, len(data), step):  # streamed in several binary frames
        ws.send_bytes(data[i : i + step])
    ws.send_json({"type": "end"})
    out: dict[str, Any] = ws.receive_json()
    return out


def test_stream_transcribes_normalises_and_detects_commands(
    client: Any, auth: dict[str, str]
) -> None:
    with _ws(client, auth) as ws:
        r = _say(ws, "என் நம்பர் ஒன்பது எட்டு டபுள் நாலு")
        assert r["type"] == "transcript" and r["text"] == "என் நம்பர் 9844"
        assert r["confidence"] == 0.95 and r["command"] is None and r["lang"] == "ta"
        assert _say(ws, "மெதுவா சொல்லுங்க")["command"] == "slower"
        assert _say(ws, "aama")["text"] == "ஆமா"
        # cancel drops what was buffered; an empty utterance is reported as silence
        ws.send_bytes(b"never mind")
        ws.send_json({"type": "cancel"})
        ws.send_json({"type": "end"})
        assert ws.receive_json()["silence"] is True


def test_stream_needs_auth_and_known_audio_type(client: Any, auth: dict[str, str]) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as e,
        client.websocket_connect(
            "/voice/stream", subprotocols=["kural.bearer", "not-a-token"]
        ) as ws,
    ):
        ws.receive_json()
    assert e.value.code == 4401
    with pytest.raises(WebSocketDisconnect) as e, _ws(client, auth, "type=text/html") as ws:
        ws.receive_json()
    assert e.value.code == 4415


def test_stream_caps_audio(client: Any, auth: dict[str, str]) -> None:
    from kural.voice.interfaces import MAX_AUDIO_BYTES

    with _ws(client, auth) as ws:
        ws.send_bytes(b"x" * (MAX_AUDIO_BYTES + 1))
        assert ws.receive_json() == {"type": "error", "code": "too_long"}


def test_tts_returns_wav_and_rewrites_numbers(client: Any, auth: dict[str, str]) -> None:
    tts = client.app.state.kural.tts.providers[0]
    r = client.post(
        "/voice/tts",
        headers=auth,
        json={"text": "Your bill is ₹1,234.50", "lang": "en", "rate": 0.8},
    )
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert r.headers["cache-control"] == "no-store" and r.content[:4] == b"RIFF"
    text, lang, rate = tts.calls[-1]
    assert "one thousand two hundred thirty four rupees" in text and rate == 0.8
    assert client.post("/voice/tts", json={"text": "hi"}).status_code == 401
    assert client.post("/voice/tts", headers=auth, json={"text": "x" * 501}).status_code == 422


def test_a_tts_call_is_counted_against_the_signed_in_user(
    client: Any, auth: dict[str, str]
) -> None:
    """K-10: the PWA's paid call is charged to its own user, not only to the global cap.

    The fake provider is free, so it isn't wrapped by the cap; wrap it here the way the
    factory wraps a real one, so the route's own attribution is what is under test.
    """
    import datetime as dt

    import redis

    from kural.core.spend import SpendCap
    from kural.voice.capped import CappedTTS
    from kural.voice.fallback import FallbackTTS

    state = client.app.state.kural
    day = dt.datetime.now(dt.UTC).strftime("%Y%m%d")
    r = redis.Redis.from_url(state.settings.redis_url)
    pattern = f"spend:tts:{day}:u:*"
    for k in r.scan_iter(pattern):
        r.delete(k)
    cap = SpendCap(state.redis, {"tts": 1000}, {"tts": 100})
    original = state.tts
    state.tts = FallbackTTS([CappedTTS(original.providers[0], cap)], 5.0)
    try:
        ok = client.post("/voice/tts", headers=auth, json={"text": "hello", "lang": "en"})
    finally:
        state.tts = original
    assert ok.status_code == 200
    # Exactly one user's counter appeared, and it counted this call.
    mine = list(r.scan_iter(pattern))
    assert len(mine) == 1 and int(r.get(mine[0]) or 0) == 1


def test_spoken_yes_without_confidence_needs_saying_twice(
    client: Any, auth: dict[str, str]
) -> None:
    before = submissions()
    run_id = _submit_until_confirm(client, auth)
    url = f"/runs/{run_id}/steps/submit/confirm"
    r = client.post(url, headers=auth, json={"utterance": "ஆம்", "spoken": True}).json()
    assert r["status"] == "ask_again" and r["say"]["en"].startswith("To be sure")
    r = client.post(url, headers=auth, json={"utterance": "ஆம்", "spoken": True}).json()
    assert r["status"] == "token_issued"
    d = wait_for(client, auth, run_id, timeout=60)
    assert d["status"] == "succeeded" and submissions() == before + 1


def test_unscored_yes_then_unclear_resets(client: Any, auth: dict[str, str]) -> None:
    before = submissions()
    run_id = _submit_until_confirm(client, auth)
    url = f"/runs/{run_id}/steps/submit/confirm"
    client.post(url, headers=auth, json={"utterance": "yes", "spoken": True})
    r = client.post(url, headers=auth, json={"utterance": "maybe", "spoken": True}).json()
    assert r["status"] == "ask_again"
    # The earlier yes no longer counts: one more yes is not enough.
    r = client.post(url, headers=auth, json={"utterance": "yes", "spoken": True}).json()
    assert r["status"] == "ask_again"
    client.post(url, headers=auth, json={"utterance": "no"})
    d = wait_for(client, auth, run_id)
    assert d["status"] == "blocked" and submissions() == before
