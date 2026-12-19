# Local-only mode

`KURAL_PROFILE=local` runs Kural with **no cloud service at all**: speech, the planner and
OCR run on the same machine or on the local network (a community PC, a college lab
server). The only traffic that leaves the machine is the sandboxed browser's, to
allow-listed official sites, through the egress proxy, exactly as in the cloud profile.

Nothing about the safety model changes. The Guard still mints tokens, the executor still
runs only signed skills, secrets still take the one secure path. Local mode only changes
*where the models run*.

## Turning it on

```
KURAL_PROFILE=local
PLANNER_PROVIDER=ollama          # or fake: the deterministic keyword planner
LLM_BASE_URL=http://ollama:11434
LLM_MODEL=<a small instruction model you have pulled>
VOICE_STT_PROVIDERS=local
VOICE_TTS_PROVIDERS=local
VOICE_LOCAL_URL=http://voice-local:8090
TELEPHONY_PROVIDER=none
WHATSAPP_PHONE_NUMBER_ID=
WHATSAPP_TOKEN=
```

`docker compose --profile local up` adds two services on the internal `api-data` network
only (no route out):

| Service | What | Models |
|---|---|---|
| `ollama` | planner LLM (`kural/llm/ollama.py`) | pulled beforehand into `./models/ollama` |
| `voice-local` | AI4Bharat IndicConformer STT + Indic Parler-TTS (`infra/voice_local`, see `docs/voice.md`) | pre-downloaded into `./models` |

OCR is always local (Tesseract with Tamil and English data, `tam+eng`, in the document
reader's limited child process, `kural/documents/_child.py`).

Both model folders are filled while the machine still has internet, by whoever sets it
up. The containers themselves can't download anything.

## The two guards (`kural/core/profile.py`)

1. **Start-up self-check.** The API (`create_app`) and the worker (`kural.executor.tasks`
   at import) call `self_check(settings)`. It logs one line per provider, for example:

   ```
   profile local; providers: planner: ollama (local, ollama); stt: local (local,
   voice-local); tts: local (local, voice-local); ocr: tesseract (local, in process)
   ```

   In the local profile, if any provider is a cloud service, start-up fails with
   `CloudProviderError` naming it. Refused: Sarvam STT/TTS, a hosted OpenAI-compatible
   planner (Groq), Anthropic, WhatsApp Cloud API keys, Twilio and Exotel. A planner or
   voice service is local only if its URL's host is local (below).

2. **Runtime egress guard.** Every HTTP client a provider adapter uses is made by
   `egress_client()` (Sarvam, local voice, the OpenAI-compatible and Anthropic
   planners, Ollama, WhatsApp, guardian push and WhatsApp notifications). In the local
   profile, a request to a non-local host raises `CloudCallBlockedError` **before a
   connection is opened**. So even an adapter that somehow slipped past the self-check
   can't send anything.

`GET /admin/health` (admin only; the public `/readyz` says just ready or not) reports
`profile` and `providers` (`kind:name:cloud|local`), so an operator can see what a running
instance uses.

**Local hosts** are loopback, private (RFC 1918, `fc00::/7`) and link-local addresses,
single-label names (compose services such as `ollama`), and names ending in `.local`,
`.internal`, `.lan` or `.localhost`. Everything else is public. A single-label name that
your resolver expands to a public host would count as local, so use compose service
names or IP addresses for local services.

The executor's browser and explore mode's page fetches are not providers: they go to the
signed skills' and registry's official sites through the egress proxy, whose ACL is the
real limit (`make gen-acl`).

## What doesn't work offline

| Feature | In local profile | Why |
|---|---|---|
| Helper (guardian) approvals | The request is made but can't be delivered; it **expires** (fails closed) | Web push goes through browser vendors' push services (cloud); WhatsApp is the Cloud API. No push sender is built in local (`kural/api/state.py`). |
| Reminders | Can be created, but delivery fails and they expire | Same: push and WhatsApp are cloud. |
| WhatsApp and phone channels | Off; turning them on refuses start-up | Meta's Cloud API and the telephony providers are cloud services. |
| Irreversible steps | Can't complete; they end safely when the helper request expires | They need a guardian token, and the helper's link only arrives by push or WhatsApp. |

Read skills, write skills with the user's own yes, the document reader, forms and
explore mode all work.

## Hardware tiers and measured latency

`make bench-local` (`scripts/bench_local.py`) runs the same self-check and then times
each stage with whatever providers are configured: planner (practice catalog), STT, TTS,
and OCR on the practice scanned letter and bill PDF. It prints JSON with p50/p95/max and
the CPU. Nothing heard, planned or read is printed.

Measured on the CPU tier only (4 vCPU Xeon @ 2.30 GHz, 15 GB RAM, no GPU), 2026-12-10:

| Stage | Provider | p50 | p95 |
|---|---|---|---|
| Planner | keyword (`PLANNER_PROVIDER=fake`) | < 1 ms | < 1 ms |
| OCR, scanned letter (PNG, 1 page) | Tesseract 5.3.4 | 274 ms | 319 ms |
| Digital PDF (bill, text layer) | pdfplumber | 102 ms | 125 ms |
| Planner | Ollama, small model | *not measured* | |
| STT, 5 s utterance | IndicConformer | *not measured* | |
| TTS, first audio | Indic Parler-TTS | *not measured* | |

The Ollama and AI4Bharat models couldn't be downloaded in the build environment (its
network doesn't allow the model hosts; decision D8 in `docs/v2-plan.md`). Fill in these
rows with `make bench-local` on the target machine, for both tiers:

| Tier | Example | Expect |
|---|---|---|
| CPU only | 4–8 cores, 16 GB RAM | Tesseract and the keyword planner are fast. A 1–3 B parameter model in Ollama and the speech models will be slow (several seconds a turn); use the keyword planner (`PLANNER_PROVIDER=fake`) if the planner is too slow. |
| GPU | 8 GB+ VRAM | The tier to aim for if the voice target (first audio < 1.5 s) matters. |

## Tests

* `tests/unit/test_local_profile.py`: host classification, the self-check (every cloud
  configuration refused), each cloud adapter blocked at call time, the app refusing to
  start, push off in local.
* `evals/local/suite.py` (`make eval`, suite `local`): with every socket connection and
  DNS lookup to a non-local address **blocked and recorded** (`evals/local/netguard.py`),
  runs the five practice flows end to end (local STT → Ollama-compatible planner →
  executor → local TTS, against small local stand-ins), then the document suite, then
  checks every cloud configuration is refused and every cloud adapter is blocked.
  Passes only with 0 outside connections and 0 outside lookups.

The stand-ins replace the real models (which CI can't download), so the suite proves
*nothing leaves the machine*, not model accuracy. Accuracy on local models is for
`make bench-local` and the dialect set on the target hardware.
