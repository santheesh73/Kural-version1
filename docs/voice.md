# Voice (phase 5)

## Pipeline
```
mic ──binary frames──▶ WS /voice/stream ──▶ STT chain ──▶ normalise ──▶ command?
                                         (fallback)                    │
                    ◀── {"type":"transcript", text, confidence, command}
Kural's line ──▶ POST /voice/tts ──▶ prepare_for_speech ──▶ TTS chain ──▶ audio/wav
```
* **Providers** (`VOICE_STT_PROVIDERS` / `VOICE_TTS_PROVIDERS`, in fallback order):
  `sarvam` (cloud), `local` (self-hosted container), `fake` (offline). Each provider
  gets `VOICE_TIMEOUT_S`; on error or timeout the next one is used and
  `kural_voice_fallbacks_total` is incremented. If all fail the client gets
  `stt_unavailable` with a bilingual line and offers the text box.
* **Only the API talks to speech providers.** The executor never sees audio; voice is
  barred by import contract from the executor, planner, token minting, DB and profile.
* **Streaming**: audio streams to the API as it is recorded; transcription happens per
  utterance (on `{"type":"end"}`), not word by word. Word-level partials from a provider
  streaming API can slot in behind the same interface later.

## Sarvam: status
No API key exists yet and the docs host was unreachable from the build environment, so
`kural/voice/sarvam.py` follows Sarvam's REST API as known (STT `POST /speech-to-text`
multipart `file`/`model`/`language_code`; TTS `POST /text-to-speech` JSON
`text`/`target_language_code`/`speaker`/`pace`/`model` → `audios[0]` base64 WAV; header
`api-subscription-key`). Fixtures in `tests/fixtures/sarvam/` are **synthetic**.
Before enabling: check the fields against the live docs, record real fixtures, run
`make bench-voice` with the key set.

## voice-local
`docker compose --profile voice-local up` builds `infra/voice_local` (AI4Bharat
IndicConformer STT + Indic Parler-TTS) on the internal network only. Pre-download the
models into `./models` (Hugging Face cache layout); the container runs offline,
read-only, as non-root, with no capabilities. `VOICE_LOCAL_FAKE=1` serves the same
contract without models; the unit tests run the adapters against it.

## Transcript normaliser (`kural/voice/normalise.py`)
NFC; Tamil numerals → digits; Tamil/English/Tanglish digit words joined
("ஒன்பது எட்டு டபுள் நாலு" → 9844, "triple zero" → 000); cardinals with Indian
multipliers ("two lakh fifty thousand" → 250000); digits the STT already wrote are left
alone ("15 12 2026"); Tanglish yes/no → Tamil script for the confirm matcher.
Known gap: fused Tamil compound numerals ("ஆயிரத்து இருநூறு") are left as words.

## Speaking numbers (`kural/voice/numbers.py`)
Money → words in the Indian system (Tamil and English); 5+ digit runs → digit by digit;
"spell out" → every number digit by digit.

## Local commands (`kural/voice/commands.py`)
Whole-utterance, deterministic: `repeat`, `slower`, `faster` (rate 0.6–1.4),
`spell_out`, `stop` (the PWA cancels the run). "please stop the request" is not a
command. Commands never reach the planner.

## Spoken confirmation without a confidence score
Sarvam returns no confidence. A spoken "yes" (`spoken: true`) with no confidence is only
accepted when said twice in a row; any other answer resets the count. Typed answers
(text fallback) are unaffected; scored answers keep the 0.80 threshold.

## Privacy and limits
Audio is held in memory for one utterance; audio and transcripts are never logged,
stored, audited or sent anywhere but the configured provider. Caps: 2 MB audio per
utterance, 500 characters per TTS request, per-user quotas (`VOICE_STT_PER_MIN`,
`VOICE_TTS_PER_MIN`), 120 s idle timeout on the socket, `no-store` on audio responses.
The Sarvam key is sent only in its header; redirects are not followed.

## Latency
`make bench-voice` (`scripts/bench_voice.py`) times STT and TTS through the configured
chain and prints p50/p95/max. Targets: STT p95 < 1.5 s, TTS p95 < 1.0 s for a short line.
