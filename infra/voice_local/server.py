"""voice-local: self-hosted Tamil/English speech for Kural (optional compose profile).

STT: AI4Bharat IndicConformer (multilingual, incl. Tamil). TTS: AI4Bharat Indic
Parler-TTS. Models are loaded lazily on first use from the local Hugging Face cache
(mount it; the container has no internet at runtime).

Contract (kural/voice/local.py is the client):
  POST /v1/stt?lang=ta|en   raw audio body -> {"text": str, "confidence": float|null}
  POST /v1/tts              {"text","lang","rate"} -> audio/wav
  GET  /healthz

VOICE_LOCAL_FAKE=1 serves the same contract without models (CI and contract tests).
Never logs audio or text. Not imported by the kural package.
"""

from __future__ import annotations

import io
import os
import struct
import wave
from functools import lru_cache
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

MAX_AUDIO = 2 * 1024 * 1024
FAKE = os.environ.get("VOICE_LOCAL_FAKE") == "1"
STT_MODEL = os.environ.get("VOICE_LOCAL_STT_MODEL", "ai4bharat/indic-conformer-600m-multilingual")
TTS_MODEL = os.environ.get("VOICE_LOCAL_TTS_MODEL", "ai4bharat/indic-parler-tts")
# Parler-TTS is steered by a plain-language voice description.
VOICES = {
    "ta": "A female speaker speaks Tamil slowly and clearly, very close recording, no noise.",
    "en": "A female speaker speaks Indian English slowly and clearly, no background noise.",
}

app = FastAPI(title="kural voice-local", docs_url=None, redoc_url=None, openapi_url=None)


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    lang: Literal["ta", "en"] = "ta"
    rate: float = Field(default=1.0, ge=0.5, le=1.5)


def _wav(samples: Any, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(
            b"".join(struct.pack("<h", int(max(-1.0, min(1.0, float(x))) * 32767)) for x in samples)
        )
    return buf.getvalue()


@lru_cache(maxsize=1)
def _stt() -> Any:  # Any: third-party model objects without type stubs
    import torch  # noqa: F401  (imported for the model's remote code)
    from transformers import AutoModel

    return AutoModel.from_pretrained(STT_MODEL, trust_remote_code=True)


@lru_cache(maxsize=1)
def _tts() -> Any:
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    model = ParlerTTSForConditionalGeneration.from_pretrained(TTS_MODEL)
    return (
        model,
        AutoTokenizer.from_pretrained(TTS_MODEL),
        AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path),
    )


def _decode(audio: bytes) -> Any:
    import torchaudio

    wav, sr = torchaudio.load(io.BytesIO(audio))
    wav = wav.mean(dim=0, keepdim=True)
    if sr != 16000:
        wav = torchaudio.functional.resample(wav, sr, 16000)
    return wav


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True, "fake": FAKE}


@app.post("/v1/stt")
async def stt(request: Request, lang: Literal["ta", "en"] = "ta") -> dict[str, Any]:
    audio = await request.body()
    if not audio or len(audio) > MAX_AUDIO:
        raise HTTPException(413, "audio empty or too long")
    if FAKE:
        # Fake mode: the "audio" is UTF-8 text (mirrors kural.voice.fakes.FakeSTT).
        return {"text": audio.decode("utf-8", "replace"), "confidence": 0.9}
    try:
        text = _stt()(_decode(audio), lang, "ctc")
    except Exception as e:  # model/codec errors -> 502, never echo content
        raise HTTPException(502, f"stt failed: {type(e).__name__}") from e
    return {"text": str(text), "confidence": None}


@app.post("/v1/tts")
def tts(body: TtsIn) -> Response:
    if FAKE:
        return Response(_wav([0.0] * 3200, 16000), media_type="audio/wav")
    try:
        model, tok, desc_tok = _tts()
        desc = desc_tok(VOICES[body.lang], return_tensors="pt")
        prompt = tok(body.text, return_tensors="pt")
        out = model.generate(
            input_ids=desc.input_ids,
            attention_mask=desc.attention_mask,
            prompt_input_ids=prompt.input_ids,
            prompt_attention_mask=prompt.attention_mask,
        )
        samples = out.cpu().numpy().squeeze()
        rate = int(model.config.sampling_rate * body.rate)  # simple pace control
    except Exception as e:
        raise HTTPException(502, f"tts failed: {type(e).__name__}") from e
    return Response(_wav(samples, rate), media_type="audio/wav")
