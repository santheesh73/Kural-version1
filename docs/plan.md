# Kural v1 — Build plan

> **Historical.** v1 is complete (phases 1–11, PRs #1–#13). The "needs …" notes in the
> baseline table below were the state before v1 and are all done; see `docs/progress.md`.
> v2 is planned in `docs/v2-plan.md`.

Source: "Kural v1 — Complete Kickoff Master Prompt". This plan maps that prompt onto
the foundation already merged (PR #1) and the open gaps branch, then lists risks and the
questions that need the developer's answer before the affected phase starts.

## 0. Starting point (already built and tested)

| Area | State |
|---|---|
| Repo, tooling, CI (lint/type/import contracts/unit/integration/E2E/audits/gitleaks) | done |
| Contracts v0 (Skill, PlannerProposal, Token, RunEvent, Receipt, AuditEvent) | done — needs v1 fields (§6) |
| DB + migration 0001 (users, devices, sessions, profiles, guardians, skills, runs, run_steps, receipts, audit_log, repair_queue, consents) | done — needs migration 0002 (§11) |
| Key ring, field encryption, skill signing, audit chain + trigger | done — needs rotation script, JWT/VAPID/guardian-link keys |
| Guard: tokens, minting, confirm detector, read-back, policy, scam shield, Guard-side binding | done — needs PSL, per-IP limits, low-STT-confidence rule |
| Executor: Celery worker, sandboxed browser, semantic driver, step engine, typed extractors | done — needs `check`/`download`/`placeholder`, progress lines, guardian_required |
| Practice site + 2 practice skills; flows A, C, D | done — needs `practice_login_status`, lookalike + off-allow-list links, Practice Mode pages |
| API: runs, WS events, confirm, secret, receipts, replay, admin read-only, dev login | done — needs auth, consent/deletion, profile, voice, cancel, metrics, full admin |
| PWA + admin shells, axe tests, E2E | done — needs every v1 screen |
| Compose stack + smoke CI job | in progress (branch `claude/close-foundation-gaps-*`) |

## 1. Phases (prompt §16 order; each ends green with `docs/progress.md` updated)

Each phase ships as its own branch + PR so CI (incl. compose-smoke) gates it.

1. **Foundation v1 deltas** — contracts v1 (description, example_utterances,
   official_domains, tos_reviewed, requires_login, on_failure, slot `ask`/`pattern`/
   `profile_field`/`enum`, step `check`/`download`/`placeholder`/`guardian_required`/
   `progress`, post `download_present`, events `clarify.required`/`guardian.pending`/
   `guardian.result`, `expires_at`, receipt `skill_version`/`repaired`/screenshots);
   migration 0002 (webauthn_credentials, otp_attempts, guardian_requests, forge_recordings,
   deletion_jobs, eval_runs, skill author/reviewer, guardian contact_ciphertext);
   new packages `kural/profile`, `kural/consent`, `kural/forge`; `core/i18n`;
   OpenTelemetry hooks + Prometheus `/metrics`; `docs/progress.md`.
2. **Security core v1** — keys: JWT, VAPID, guardian-link; `scripts/rotate_field_keys.py`;
   scam shield on the Public Suffix List (`tldextract` with bundled snapshot, no network);
   per-IP limiter; confirm detector honours STT confidence + silence; import-linter adds
   `profile` (only it decrypts profile fields), `repair` (no executor/skills publish),
   executor ↛ repair.
3. **Executor + practice site v1** — `check`, `download` (type/size scan, per-run tmpfs,
   signed short-lived URL, TTL delete), progress `say` ≤3 s cadence, screenshots with
   secret fields masked (encrypted refs), `guardian_required`, politeness (per-domain
   concurrency 1, inter-step delay, short TTL cache for identical reads), CAPTCHA
   detection → handoff event; `practice_login_status` (fake OTP); practice site gains
   lookalike link, off-allow-list link, login page, Practice Mode tutorial pages.
4. **API + realtime** — passkeys (py_webauthn, UV required), OTP fallback (attempt limits,
   lockout), 15-min access + rotating device-bound refresh (httpOnly cookie + CSRF),
   re-auth for sensitive changes, devices list/revoke; profile endpoints (last4 only);
   consent grant/withdraw/versioning; `POST /me/delete` → deletion job → tombstones;
   `POST /runs/{id}/cancel`; full admin CRUD; complete OpenAPI → TS client generation.
5. **Voice** — STT/TTS interfaces; Sarvam Saaras (streaming) + Bulbul adapters (respx
   tests, recorded fixtures); `voice-local` container (IndicConformer + Indic Parler-TTS,
   optional profile in compose); fake; transcript normaliser (NFC, Tamil numerals,
   Tamil/English number words incl. "double four", Tanglish map); number speech;
   provider fallback on error/timeout; `WS /voice/stream`, `POST /voice/tts`; local
   commands (repeat/slower/faster/spell out); latency benchmark harness.
6. **Planner** — adapters: Anthropic, OpenAI-compatible, Ollama (models from env only);
   catalogue prompt (titles, descriptions, example utterances, slot specs);
   tool-calling/JSON-schema output; one-question-at-a-time clarification; saved-profile
   offer ("ending 4417?"); low-confidence → rephrase or top-2 yes/no; PII placeholdering
   before prompts; recorded-response suite.
7. **PWA** — all §13 screens, Workbox SW (shell only) + offline screen, text fallback as
   a permanent accessibility option, earcons/haptics, repeat/slower/spell-out, Tamil
   font, keyboard-only E2E for read + write; vitest-axe per screen; `docs/accessibility.md`.
8. **Guardian** — pairing (6-digit code, helper WhatsApp OTP, voice confirm), signed
   single-use 5-min approval links (approve/deny only, masked values), WhatsApp Cloud
   API (template messages) + Web Push (VAPID) adapters + fake, voice revoke, guardian
   secret entry link, user told on every guardian action; tests.
9. **Repair + Skill Forge + admin** — repair: masked a11y snippet as untrusted data →
   schema-validated locator only → re-check in fresh context → auto-run only for `read`;
   queue with before/after/evidence; forge: headed recorder via proxy, accessibility
   snapshot capture, values → placeholders at capture time, compiler → draft, diff,
   review by a different admin (solo-dev override with warning), sign/publish server-side,
   ACL regeneration; admin screens incl. eval dashboard and fixture health checks.
10. **Live skills** — see §3 below; fixtures under `skills/live/fixtures/`.
11. **Evals + hardening** — `make eval`: dialect manifest + WER/intent scoring, ≥20
    injection pages, drift fuzzer (mutators + survival with/without repair), latency,
    leak scan; user-study kit; results → `eval_runs`, admin dashboard, `docs/evals.md`;
    threat-model review; docs completion.

**Status (2026-12-06):** phases 1–10 merged; phase 11 is the last PR. Per-phase
detail in `docs/progress.md`, results in `docs/evals.md`.

## 2. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Live sites' ToS forbid automation (e.g. railway booking/enquiry portals) or show CAPTCHAs | Skill may have to be dropped or rely on handoff | ToS review recorded per skill; prefer official APIs; drop + document if prohibited |
| Live sites unreachable from the build environment | Can't author against real pages | Build against fixtures, mark `status: review` (prompt §9.2 allows this) |
| No provider credentials (Sarvam, LLM, WhatsApp) | Real adapters untested end to end | respx-mocked contract tests + recorded responses; manual opt-in live check |
| WhatsApp Cloud API needs Meta business verification + approved templates | Guardian messages can't go live quickly | Web Push fallback works without Meta; templates documented |
| IndicConformer / Parler-TTS are multi-GB, GPU-preferred | Can't run in CI | Optional compose profile; CI uses fake; latency warning on CPU |
| No Docker daemon in the agent's container | Compose only verifiable in CI | `compose-smoke` CI job (per phase) |
| Passkeys in automated E2E | Hard to test | Chromium virtual authenticator via CDP in Playwright |
| Phone OTP needs an SMS provider (not named in the prompt) | OTP fallback can't send | Interface + fake; WhatsApp OTP adapter reused if acceptable |
| Scope (11 phases) | Many sessions | One PR per phase; app runnable after each |

## 3. Open questions (need the developer's answer)

1. **Live skills targets & access** — which Tamil Nadu university (skill 2) and which
   college portal (skill 5, needs a test account you own)? Railway PNR: the public
   enquiry portals restrict automated access and use CAPTCHAs; OK to drop it or use an
   official/licensed API if you have one?
2. **Credentials** — which can you provide later as environment secrets: Sarvam API key,
   an LLM provider (Anthropic / OpenAI-compatible / Ollama host), WhatsApp Cloud API
   (phone number id, token, approved templates)? Without them, adapters ship tested
   against mocks only.
3. **OTP fallback channel** — SMS provider of your choice, or WhatsApp OTP via the same
   Cloud API?
4. **Delivery cadence** — one PR per phase, merged automatically when CI is green
   (as with PR #1), or wait for your review each time?
5. **Solo-dev publishing** — enable the "same admin may review" override (with warning)
   for development?

## 4. Decisions (answered 2026-12-05)

1. **Cadence:** one PR per phase, merged by Claude when CI (incl. compose-smoke) is green.
2. **LLM:** Llama models via **Groq** (OpenAI-compatible endpoint) — the OpenAI-compatible
   adapter is primary (`PLANNER_PROVIDER=openai`,
   `LLM_BASE_URL=https://api.groq.com/openai/v1`); model and key from env. Anthropic/Ollama adapters still built, tested against mocks.
   **No Sarvam or WhatsApp credentials for now:** voice adapters and the WhatsApp notifier
   are tested against recorded/mocked responses; Guardian delivery uses Web Push (VAPID,
   self-generated keys) + fake in practice.
3. **Live skills 2 and 5:** built against sanitised fixtures with configurable targets,
   `status: review`, until real targets are named.
4. **Skill 4 (railway PNR):** dropped; ToS/CAPTCHA reasoning documented; extension point
   kept for an official API.
5. Open: OTP fallback channel (SMS provider vs WhatsApp) — interface + fake until decided;
   solo-dev review override — enabled in dev only, with a warning.
