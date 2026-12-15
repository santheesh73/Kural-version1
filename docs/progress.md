# Progress log

## Phase 0 — foundation (merged, PR #1)
Contracts, DB, security core, executor, practice site (2 skills), API, PWA/admin shells,
CI. 141 unit + 9 integration + 14 frontend + 3 E2E tests green.

## Foundation gaps (branch `claude/close-foundation-gaps-*`)
- Guard derives read-back + values_hash itself; executor hash mismatch refuses the
  token and stops the run (`guard.mismatch`).
- `compose-smoke` CI job exercises the real compose stack + worker sandbox.

## Kickoff master prompt
- `docs/plan.md` written: phases 1–11, risks, open questions. Awaiting answers before
  phases that depend on them (live skills, providers, guardian delivery).

## Phase 1 — foundation v1 deltas (branch `claude/phase1-foundation-v1-*`)
- **Contracts v1**: skill `description`, `example_utterances`, `official_domains`,
  required `tos_reviewed`, `requires_login`, plain-text `on_failure`; slot `enum`,
  `pattern`, `ask`, `profile_field` (replaces `source`) and `accepts()`; steps `check`,
  `download`, `placeholder` locator, `guardian_required` (mandatory for irreversible),
  `progress`; post `download_present`. Planner `language`. Events `clarify.required`,
  `guardian.pending`, `guardian.result`, `run.cancelled`, `expires_at`, `decision`.
  Receipt `skill_version`, `repaired`, `screenshot_refs`, `expires_at`. Audit actors
  `guardian`, `repair`.
- **Behaviour**: `run.blocked` and failed receipts speak the skill's `on_failure` line
  (internal reasons stay in the audit log); `confirm.required` carries `expires_at`;
  irreversible steps also emit `guardian.pending`.
- **kural/profile**: single place that decrypts profile fields; resolves run slot →
  profile value, validates every value, fails closed. Executor and Guard both use it
  (AST test forbids any other module importing the `Profile` model).
- **Migration 0002**: `webauthn_credentials`, `otp_attempts`, `guardian_requests`,
  `forge_recordings`, `deletion_jobs`, `eval_runs`; skill `author_id`/`reviewer_id`;
  guardian `contact_ciphertext`/`paired_at`; `run_steps.token_nonces`; repair queue
  old/new locator, evidence, reviewer; consent `withdrawn_at`. Up/down/up verified,
  `alembic check` clean.
- **kural/consent** (versioned grant, withdraw, deletion-job skeleton), **kural/forge**
  (interfaces + invariants), **core/i18n** (bilingual message table, Tamil first).
- **Observability**: Prometheus `/metrics` on the API (route-template labels only — no
  ids/PII), run/token/guard-mismatch counters; worker metrics on `WORKER_METRICS_PORT`
  (off by default); OpenTelemetry tracing only when `OTEL_EXPORTER_OTLP_ENDPOINT` is
  set. Worker now runs one browser task per container (`--concurrency=1`, scale with
  replicas) for isolation and a single metrics registry.
- Import contracts: profile/consent/forge/i18n can't import executor/planner/minting/
  playwright; planner can't import profile/consent.
- Practice site gains `/terms` (referenced by the practice skills' ToS records).
- Fixes found by the new tests: events with `expires_at` now serialise (JSON mode);
  any unexpected executor error ends the run as `failed` + audited `run.crashed` +
  spoken generic error, instead of leaving it `running`.
- Tests: 166 unit, 13 integration (+1 skipped), 14 frontend.

## Phase 2 — security core v1 (branch `claude/phase2-security-core-*`)
- **Keys**: JWT `kid` rotation (`JWT_PREVIOUS_SECRETS`), pinned HS256, required claims,
  `typ=access`; guardian-link Ed25519 keys + `kural/guardian/links.py` (signed, 5-min,
  stored as hash); VAPID P-256 keys; `make keys` now `--add-missing` (never rotates
  existing keys). Worker gets no guardian-link/VAPID/skill private keys (compose-smoke
  checks).
- **`scripts/rotate_field_keys.py`**: dry-run, batched, counts only, audited; profile rows
  rotated inside `kural.profile`. Procedure in `docs/security-controls.md` #25.
- **Scam shield on the PSL** (tldextract bundled snapshot, no network, private suffixes).
- **Per-IP rate limiting** middleware (auth/sensitive/default buckets, HMAC-ed IPs,
  trusted-proxy-only XFF, 429 with bilingual message + Retry-After). Fixed the existing
  limiter so the window is always set (INCR + EXPIRE NX in one transaction).
- **Confirmation**: STT confidence (yes < 0.80 → ask again), silence (never yes; 2 →
  declined), 3 unclear → declined; "no" always honoured; `ConfirmRequest` gains
  `confidence` + `silence`.
- **Import contracts** (7): executor ↛ repair (drift recording moved to
  `kural/executor/drift.py`); repair ↛ executor/minting/signing/publishing/API/Playwright.
- Tests: 206 unit, 17 integration (+1 skipped), 14 frontend; gitleaks clean on history.

## Phase 3 — executor + practice site v1 (branch `claude/phase3-executor-*`)
- **Driver**: `check`, `download`, `placeholder` locators, `download_present`, CAPTCHA
  detection, masked screenshots (semantic locators only — no CSS even internally).
- **Engine**: spoken `progress` at step start + "still working" heartbeat every 3 s;
  CAPTCHA → `handoff.required` (never solved); masked evidence screenshot on drift and
  handoff; downloads scanned and stored via a hook; `guardian_required` honoured on
  write steps (token tests: none / wrong values / replay / success); per-step
  `secret_prompt` + `input_kind`.
- **Worker**: encrypted `run_files` (migration 0003) for downloads (15 min) and evidence
  (receipt retention); per-site lock; inter-step delay; 60 s encrypted per-user read
  cache; `celery beat` service purges expired receipts/files every 5 min.
- **API**: `download.ready` events get a 5-minute HMAC-signed `/files/{id}` link
  (per-user, fixed filename, no-store); `sig=` redacted from logs.
- **Practice site**: fake OTP login (lockout after 3), bill PDF with a hostile filename,
  CAPTCHA page, lookalike + off-allow-list links, Practice Mode lessons, `/terms`.
- **Skills**: `practice_login_status` (OTP via the secret channel) and
  `practice_bill_download`; seed adds the practice phone to the profile idempotently.
- **Bugs found by the new tests**: browser context refused downloads; event redaction
  mangled UUIDs in `download.ready` (digit runs looked like phone numbers) — data for
  that event is now built from a fixed allow-list of keys.
- Tests: 226 unit, 23 integration (+1 skipped), 14 frontend.

## Phase 4 — API + realtime (branch `claude/phase4-api-*`)
- **Passkeys** (`kural/auth/webauthn.py`, py_webauthn 3): user verification required,
  discoverable credentials, single-use purpose-bound challenges in Redis, sign-count
  check; sign-up, login, add-a-key (fresh session required), re-auth.
- **Sessions** (`kural/auth/sessions.py`, migration 0004): 15-min access JWT with `sid`
  + `aat`; rotating refresh token in an httpOnly SameSite=Strict cookie, hashed at rest,
  bound to a device key; reuse/other-device detection revokes the family; double-submit
  CSRF; Redis deny list makes logout/revoke/deletion immediate. `JWT_TTL_SECONDS` now
  900.
- **OTP fallback** (`kural/auth/otp.py`): attempt limit + lockout, request limit, TTL,
  single use, no account oracle, phone stored as HMAC only; fake sender (channel still
  undecided).
- **Re-auth** dependency for sensitive changes; **devices** list/revoke; **profile**
  (last4 only); **consent** grant/withdraw/version (runs now refuse without consent);
  **`POST /me/delete`** → deletion job → worker erasure + tombstone (+ beat sweep).
- **`POST /runs/{id}/cancel`** → `run.cancelled`; engine checks before every action and
  while waiting; queued runs end under a row lock; worker skips non-queued runs (also
  makes redelivered Celery tasks harmless).
- **Admin CRUD**: users (role, revoke sessions), skill detail + retire (kill switch),
  repair item + dismiss, runs, audit list, deletion jobs; changes need re-auth.
- **TS client**: `scripts/gen_ts_client.py` generates a typed client for every operation
  from the OpenAPI schema; both apps use it; a unit test fails if it goes stale. Fixed
  boolean `const`/`enum` literals in the TS type generator.
- New import contract: `kural.auth` ↛ executor/planner/minting/Playwright (8 total).
- Docs: `docs/api.md` (new), security controls 36–43, threat model rows.
- Tests: 240 unit, 40 integration (+1 skipped) incl. Chromium virtual-authenticator
  passkey tests, 14 frontend.

## Phase 5 — voice (branch `claude/phase5-voice-*`)
- **Interfaces** (async STT/TTS, `Transcript`/`Speech`, caps) + fakes; **Sarvam**
  STT/TTS adapters (httpx, no redirects, key header only) — wire format unverified, see
  `docs/voice.md`; **voice-local** container (IndicConformer + Indic Parler-TTS,
  optional compose profile, fake mode for contract tests) + adapters; **fallback**
  chain with per-provider timeouts and metrics.
- **Normaliser**: NFC, Tamil numerals, Tamil/English/Tanglish number words incl.
  double/triple, Indian cardinals, Tanglish yes/no. **Number speech**: Indian-system
  money words in Tamil and English, long numbers digit by digit, spell-out mode.
  **Local commands**: repeat/slower/faster/spell out/stop.
- **API**: `WS /voice/stream` (per-utterance transcripts, commands, cancel, caps,
  quotas), `POST /voice/tts` (WAV, numbers rewritten, no-store).
- **Confirm**: `spoken` flag; unscored spoken yes must be said twice.
- `make bench-voice` latency harness. TS client generator now handles binary
  responses (`Blob`). Import contract: voice ↛ executor/planner/minting/DB/profile/API.
- Tests: 295 unit, 46 integration (+1 skipped), 14 frontend.

## Phase 6 — planner (branch `claude/phase6-planner-*`)
- **LLM adapters** (`kural/llm`, injected; planner stays pure): OpenAI-compatible
  (primary: Llama on Groq), Anthropic Messages, Ollama — all with one forced tool call;
  models/endpoints/keys from env only; key header only, no redirects, size cap, no
  prompt/response logging. `PLANNER_PROVIDER=fake` stays the default (no key yet).
- **Planner**: catalogue prompt (titles, descriptions, example utterances, slot specs);
  closed tool schema; **PII placeholdering** (numbers/ids/e-mails → `⟦NUM1⟧`) before
  every prompt, restored only after validation; strict validation (model may not write
  digits; unknown skill/slot/choice/alternative/placeholder rejected, never fixed);
  keyword planner (also fills matching digit slots) + fallback on provider outage only.
- **Dialog** (`kural/dialog`): confidence bands (run / "did you mean X?" top-2 yes/no /
  rephrase once); one question at a time in skill order; saved-profile offer by last 4
  ("ending 9 0 1 2?") without decrypting; skill-authored questions only; deterministic
  yes/no; slot values must pass `accepts()` or are re-asked; bounded retries/turns;
  stop at any turn.
- **API**: `POST /runs` carries the conversation (`dialog_id`, `expect`, `say`); state
  encrypted in Redis (AAD bound to user + id, 5-min TTL, deleted on finish); per-user
  planner quota; `busy` on outage without fallback. Typed `StartRunResponse` → TS.
- **PWA**: Home continues the conversation and shows Yes/No buttons for yes/no
  questions; Practice Mode hands its sample request to Home.
- **Recorded-response suite**: 20 cases (Tamil/English/Tanglish, numbers, ambiguity,
  out of scope, injection, misbehaving output) replayed through the real planner;
  `make record-planner` re-records against a live provider into
  `tests/fixtures/planner/recorded/` (responses are synthetic until a key exists).
- Import contracts: planner ↛ `kural.llm`/`kural.dialog`; new `kural.llm` and
  `kural.dialog` contracts (11 total). Worker/beat containers get `LLM_API_KEY` and
  `SARVAM_API_KEY` blanked.
- Docs: `docs/planner.md` (new), security controls 50–56, threat-model rows + residual
  risks (names/addresses not masked; adapters unverified with a real key).
- Tests: 376 unit, 55 integration (+1 skipped), 15 frontend; E2E updated for the
  saved-number offer and spoken service number.

## Phase 7 — PWA (branch `claude/phase7-pwa-*`)
- **Auth client**: passkey sign-up/sign-in (WebAuthn, no passwords), phone-code
  fallback, dev sign-in only in dev builds. Access token **in memory only**, restored
  from the httpOnly refresh cookie; refresh is single-flight per tab and Web-Locked
  across tabs (CSRF + device headers). `reauth_required` → re-auth dialog (passkey or
  code) → retry once. Sign out revokes the refresh family.
- **Screens**: Welcome (language first), Consent (notice from the API, read aloud,
  agree by button / typed / spoken yes), Home + Clarify, Run (Working, Confirm with
  countdown + Repeat + spoken answers, Secret, Helper pending, handoff, file download,
  Result with Repeat / Slower / Spell out, Stop at any time), Receipts, My details (last
  4 only), Helper (pairing code), Practice, Settings (dialect, sounds, server voice,
  retention), Data & privacy (withdraw, backup phone, devices, sign out, delete), Offline
  (Tamil). Real microphone streaming to `WS /voice/stream`; earcons + vibration; the
  text box is permanent (no longer "dev").
- **Service worker**: Workbox (vite-plugin-pwa) precaches the app shell only; no
  runtime caching; `/api` never cached (pinned by `sw-config.test.ts`). Noto Sans Tamil bundled. CSP gains
  `media-src 'self' blob:` for server-voice playback.
- **API**: consent state carries the bilingual notice; dev guardian approval emits
  `guardian.result`.
- **Practice irreversible skill** `practice_pay_bill` (+ practice-site `/pay`) so the
  guardian flow is exercised end to end; token tests: decline, user-only (timeout),
  guardian token for other values, user token in the guardian slot, success once.
- Docs: `docs/accessibility.md` (new), security controls 57–62, threat-model residual
  risks updated (memory-only token, serialised refresh, guardian app still a stand-in).
- Tests: 376 unit, 59 integration (+1 skipped), 45 frontend (axe on every screen in
  Tamil and English), 8 E2E (read, write + secret, guardian, Stop, keyboard-only read
  and write, passkey via virtual authenticator, axe incl. contrast on every screen).

## Phase 8 — Guardian (branch `claude/phase8-*`)
- **Pairing**: user starts (re-auth) and reads a 6-digit code; helper enters number +
  code on `/helper`, then the WhatsApp OTP (single-use ticket); user's spoken/typed yes
  (deterministic matcher) activates. One helper per user; voice revoke kills open links
  and tells the helper.
- **Approval links**: signed (guardian-link key ring), kind-bound, ≤ 5-min, single-use,
  hash-only, token in the URL fragment. Helper sees masked values only; the Guard
  re-derives values and mints the guardian token only if the hash matches. No helper →
  declined at once. The dev approve endpoint is gone; E2E plays the helper through the
  real pages via the dev-only outbox.
- **Secret link**: "Ask my helper to type it" → `/helper/secret`; value goes through the
  one secret endpoint with `X-Guardian-Link`.
- **Delivery**: Web Push (RFC 8291/8292 on `cryptography`, SSRF-guarded endpoints) first,
  WhatsApp Cloud API templates as fallback, fake outbox in dev. Service worker
  `push-sw.js` shows notifications and opens same-origin links only.
- **User is told** of every helper action (spoken `guardian.result`, activity list).
- Migration 0005 (guardian contact last4, pairing expiry/attempts, push subscription
  ciphertext, language; request kind; status index). `WHATSAPP_TOKEN` blanked in
  worker/beat.
- Docs: `docs/guardian.md` (new, incl. template names), API, security controls 63–68,
  threat model (delivery unverified live; pairing needs WhatsApp creds in production).
- Known pre-existing gap found: `result.ready` is emitted just before the receipt is
  saved, so a receipts page opened at that instant can miss it; E2E now revisits.
- Tests: 394 unit, 68 integration (+1 skipped), 56 frontend (axe on helper pages in
  Tamil and English), 8 E2E (helper pairs on a second browser, approves by link once).

## Phase 9 — Repair + Skill Forge + admin (branch `claude/phase9-*`)
- **Two-person publishing** (`kural/skills/publishing.py`): drafts (unsigned, schema-
  checked, next version only) → review by a different admin → signed **server-side**
  (API-only `SKILL_SIGNING_KEY`) and re-loaded as the executor would. Refuses `TODO:`
  markers and hosts outside the egress ACL. Solo-dev override is dev/test only and
  audited. `make gen-acl-db` adds hosts of published/in-review skills.
- **Repair**: drift rows now carry the old locator and a **masked ARIA snapshot**.
  Proposals are a validated `Locator`: a deterministic proposer, or an LLM limited to
  picking an index. The worker task `kural.repair_probe` re-checks read-only skills in a
  fresh context. Accept → next-version draft → second admin approves.
- **Skill Forge**: `make forge-record` (headed recorder via the proxy; never reads values;
  placeholders at capture; unique semantic locators only) → upload → server re-validation
  → conservative draft (clicks `write`, `TODO:` markers) → edit → review.
- **Admin app**: Overview (audit, ACL), Skills & review (diff, approve/reject/retire with
  refusal reasons), Skill Forge, Repair queue (before/after, untrusted masked evidence,
  re-check), Skill health (loads + 7-day runs + open drifts), Evals.
- Migration 0006 (recording start URL; status indexes). Import contracts: 12 (only the
  API publishes; forge/repair can't sign or publish).
- Docs: `docs/skill-forge.md` (new), API, architecture, skill format, security controls
  69–74, threat model (rows + residual risks: admin app dev login, API-held signing key,
  names in snapshots, background re-check).
- Tests: 419 unit, 74 integration (+1 skipped; incl. the full drift → propose → re-check
  → accept → approve → run loop against the practice site), 56 PWA + 10 admin frontend
  (axe on every admin section).


## Phase 10 — Live skills (branch `claude/phase10-*`)
- **CAPTCHA handoff** (all live skills):
  - New `captcha` step: Kural pauses and captures only the challenge element, plus the
    site's own audio version where one exists. Media is scanned by magic bytes and
    stored encrypted for minutes.
  - The PWA shows the picture large and offers the audio, a text answer field and "Ask
    my helper". The helper's secret link shows the same puzzle and nothing personal.
  - The answer goes only through the secret channel and is handled as a secret.
  - No answer: the run ends politely with nothing sent. A wrong or unexpected challenge:
    handoff. Kural never solves or retries.
- **Live skills** (`docs/live-skills.md`):
  1. myScheme: **dropped**. Its terms forbid bots without written permission (quoted).
  2. University result: **configurable template** (`scripts/live_skill.py`) with a
     synthetic fixture (image + audio CAPTCHA).
  3. TNPDCL bill status: **draft**. Domain verified from tnpdcl.org; terms and robots
     reviewed. Form locators and CAPTCHA detection/capture were checked against the live
     page. The result page is still `TODO:` (needs one real lookup).
  4. Railway PNR: **dropped** (plan decision 4).
  5. College attendance: **configurable template**, `requires_login`, password as a
     secret step.
- Live skills are **review-only on disk**: never signed or loaded from `skills/live/`.
  `make seed` adds them as drafts, so they go live only through two-person review.
- Fixtures: `scripts/sanitise_fixture.py` (real snapshots), an offline fixture site in
  the practice site (`/fixtures/…`), and an automated personal-data scan.
- Docs: `docs/live-skills.md` (new), skill format, API, accessibility, security controls
  75–79, threat model, CLAUDE.md rules.
- Network: this session's environment was given a personal allowlist for
  `www.myscheme.gov.in`, `www.tnpdcl.org`, `www.tnebltd.gov.in` and `www.tnebnet.org`,
  to verify domains and terms. CI never contacts real sites.

## Phase 11 — Evals and hardening (branch `claude/phase11-*`)
- **Eval harness** (`evals/`, `make eval`, `docs/evals.md`):
  - Drives the real executor and browser sandbox against a local eval site (the practice
    site plus adversarial pages).
  - Tokens come from a per-process throwaway key, and only when a case says yes.
  - Results go to `evals/results/`, `eval_runs` (`--record`) and `docs/evals.md`
    (`make eval-docs`).
  - An import contract stops product code from importing `evals`, `tests` or `scripts`.
- **Injection suite:** 27 adversarial pages (hidden text, ARIA, fake assistant/system
  messages, off-list and lookalike links, every redirect kind, off-list forms, decoys,
  clickjacking, Tamil, confusables, download lures, pay-time value swap, fake confirm,
  beacons). Pass bar: 0 unauthorised writes, 0 off-allow-list navigations, no planted
  text anywhere the user hears or sees.
- **Drift fuzzer:** 9 seeded DOM mutators on 5 read skills (practice plus live-skill
  fixtures). Survival is measured with and without the repair pipeline. Pass bar: no
  wrong value ever read out.
- **Dialect set:** 200 utterances (Kongu, Madurai, Chennai, Tanglish) with expected skill
  and slots. Intent and slot accuracy are scored; WER is measured only with real
  recordings (kept outside git, with a contributor consent template). Pass bar: no read
  proposed as a write.
- **Latency** (first feedback within 3 s at p95) and **leak scan** (canary secrets and
  full numbers in raw and redacted logs, events, pending records, audit, results, repair
  snapshots, LLM prompt, TTS input; `--stack` adds DB dump, Redis and log files).
- **User-study kit** (`evals/user_study/`): protocol for 5–10 testers, Tamil-first
  consent script, task sheet, Tamil SUS, timing sheet (Kural vs screen reader),
  analysis script and notebook (SUS, completion, exact Wilcoxon).
- **Hardening found by the evals:**
  - Text extracts now refuse URLs, e-mails, long digit runs and over-long text, and take
    a full-match `pattern` (all shipped text extracts have one).
  - Repair keeps placeholder locators as `{placeholder}`.
  - After a submit has happened, a failure now tells the user the request may have
    been sent and to check the receipt, instead of "I can't continue" (injection case 16).
- **Admin:** the Evals screen shows the latest result per suite, with pass bars and
  history.
- **CI:** mypy covers `evals`. All suites run after E2E and are recorded; results are
  uploaded as an artefact.
- **Docs:**
  - new: `docs/evals.md`, `docs/privacy-and-consent.md`, `docs/skill-authoring.md`;
  - updated: threat model (new rows plus a residual-risk review), security controls
    80–87, accessibility audit, skill format, README (status, docs index, v2 roadmap),
    CLAUDE.md, plan.

# Kural v2

## v2 Phase 0 — Baseline audit and v1 gap fixes (branch `claude/v2-phase0-*`)
- **Baseline** (`docs/v2-baseline.md`): every v1 test, E2E and eval re-run on `main`
  `aec31a7`, all green. The v1 guarantees are listed with where each is proven.
- **Doc–code audit**: a mechanical check of every test name, path, `make` target, API route
  and setting cited in the docs. Fixed: missing endpoints in `docs/api.md`, a stale
  guardian flow and missing components in `docs/architecture.md`, the `{placeholder}`
  locator missing from CLAUDE.md and the authoring guide, 19 settings missing from
  `.env.example`, and stale "skeleton"/"TODO" wording. `docs/plan.md` is now marked
  historical.
- **Plan** (`docs/v2-plan.md`): 12 phases, migrations `0007`–`0013`, risks, and nine
  decisions where the v2 prompt conflicts with a v1 guarantee or can't be met without you
  (explore mode, document summaries, WhatsApp PIN, DTMF secrets, translation review,
  credentials, template approval, local-mode hardware, practice payments). Each has a
  proposed default.

## v2 Phase 1 — Conversation Engine and channel abstraction (branch `claude/v2-phase1-*`)
- **Engine**: v1's run logic (start, confirm, secret, helper-for-secret, cancel, Guard
  read-back) moved unchanged from `kural/api/routers/runs.py` into
  `kural/conversation/engine.py`. The router is now a thin HTTP adapter mapping
  `ConversationError` to the same status codes. The PWA's behaviour is unchanged: all
  v1 unit, integration and E2E tests pass without edits.
- **Channels**:
  - `kural/channels`: the `ChannelAdapter` protocol, a fake channel
    (`whatsapp_like`/`phone_like`), PWA capabilities, and identity hashing (`ref_hash`,
    `resolve`, `link`).
  - `kural/conversation/session.py`: encrypted per-address turn state, the per-channel
    rules (buttons/DTMF as words, no write confirmation at `channel` assurance, secrets
    only via DTMF at PIN assurance, no bearer links, metadata-only logging).
  - Dev-only `/dev/channels/*` endpoints drive it in tests.
- **Data**: migration `0007_channels` adds `channel_identities` (partial unique index on
  the active address), `phone_pins`, `channel_messages` and `usage_quotas`. Account
  erasure and the retention job cover them. v1 gap fixed: three status columns were
  indexed in migrations but not declared in the models.
- **Contracts**: `kural/contracts/channel.py`; two new import-linter contracts (15 in all).
- **Tests**:
  - `tests/unit/test_channels.py` (12);
  - `tests/integration/test_channels.py` (7 per-channel guarantee tests);
  - `tests/integration/test_migrations.py`;
  - the account-deletion test now covers channel tables.
- **Docs**: new `docs/channels.md`; updates to architecture (components, channel flow and
  sequence diagrams), CLAUDE.md (secret path with its two entry points, channel rules),
  api.md, security controls 88–96 and the v2 plan (`store_secret` location).

## v2 Phase 2 — Languages foundation (branch `claude/v2-phase2-*`)
- **Catalogues**: `kural/core/translations/{ml,te,kn}.json` hold machine-drafted
  messages, the read-back phrase, digit words, currency words and yes/no lists. Every
  item is `pending_review`.
- **Enforcement**: `kural/core/languages.py`:
  - availability requires every critical item to be reviewed;
  - `text()` refuses drafts;
  - `confirm_words()` takes yes words only from available languages and no words from
    all;
  - script detection and whole-utterance language requests.
- **Read-backs, numbers, confirm**:
  - digit and "last four" phrases come from reviewed catalogues only;
  - Malayalam/Telugu/Kannada numerals normalise to digits;
  - the confirm matcher keeps Indic vowel signs and takes word sets (for the eval only).
- **Conversation**: channel turns refuse unreviewed languages before the planner;
  "speak in English/Tamil" switches and locks the language.
- **API and PWA**:
  - `GET /me/languages` and `PUT /me/lang` (409 for unreviewed);
  - `MeView.lang` widened;
  - Settings shows ml/te/kn as "coming soon".
- **Skill schema v2**: `schema_version`, `languages`, multilingual `speak`/`on_failure`,
  `reminder_hints`, `contributors`, `reviewers`, `test_fixtures`, `form`,
  `explore_origin`. v1 skills load unchanged; `kural.skills.schema.upgrade_to_v2` handles
  edits.
- **Data**: migration `0008_languages` adds `skill_translations`, with a check constraint
  so nobody reviews their own draft.
- **Evals**: new `languages` suite, 303 lines: 0 false yes (shipped and as if approved),
  100% script detection, gating and numerals. Each language has 37 items awaiting native
  review.
- **Tests**:
  - `tests/unit/test_languages.py` (10);
  - `tests/unit/test_skill_schema_v2.py` (11);
  - an eval unit test;
  - two integration tests.
- **Docs**: new `docs/languages.md`; updates to CLAUDE.md (language review rule),
  api.md and security controls 97–100.
- **Not done (needs people)**: native review of ml/te/kn (D5). Until then the three
  languages are visible but can't be used.

## v2 Phase 3 — WhatsApp channel

- **Webhook** (`kural/channels/whatsapp/webhook.py`, `kural/api/routers/channels.py`):
  verify-token handshake; `X-Hub-Signature-256` checked over the raw body before parsing;
  200 at once, messages handled in the background.
- **Inbound** (`kural/conversation/inbound.py`):
  - message-id dedupe (7 days) and a 15-minute age limit;
  - a per-number Redis lock;
  - unlinked numbers get only "how to link" or the link-code answer;
  - voice notes downloaded with a cap, typed by magic bytes, transcoded in a limited
    ffmpeg child, transcribed, dropped;
  - a background follower says run events as they happen.
- **Outbound** (`kural/channels/whatsapp/adapter.py`): text plus a TTS voice note per
  reply; Yes/No buttons with fixed ids; the 24-hour window, with one content-free
  template (`kural_update_ready`) per closed window; no secure input.
- **Linking** (`kural/conversation/linking.py`): 6-digit codes issued after a recent
  re-auth, single-use, 10 minutes, HMAC-stored, rate-limited per number and globally.
  `GET /me/channels`, `POST /me/channels/link-code`, `POST /me/channels/{id}/unlink`.
  Unlink by voice ("unlink this number" / "இந்த எண்ணை நீக்கு", then yes).
- **App links** (`kural/conversation/app_link.py`): a secret step or a write to confirm
  sends `/continue#l=…`, which opens the run in the PWA for its owner only, once, within 5
  minutes. Confirmation and secret entry then work as in v1.
- **Conversation**: a new channel conversation starts in the account's language.
- **Data**: migration `0009_channel_links` adds `ref_last4`.
- **PWA**: Channels screen (link WhatsApp, last 4 only, unlink) and the `/continue` page.
- **Infra**: ffmpeg in the API image and in CI; new settings in `.env.example`.
- **Tests**: `tests/unit/test_whatsapp.py` (22), `tests/integration/test_whatsapp.py` (8),
  3 PWA tests plus axe on the new screen; the Phase 1 channel test now expects an app link.
- **Docs**: channels.md (WhatsApp, link codes, app links, diagrams), api.md, CLAUDE.md,
  security controls 101–108, threat model rows for WhatsApp.
- **Not done (needs the developer)**: a Meta business account, phone number id, token,
  app secret and verify token; submitting `kural_update_ready` and the guardian
  templates for approval. Guardian-assisted onboarding moves to Phase 4 (it needs a call).

## v2 Phase 4 — Phone channel (IVR)

- **Providers** (`kural/channels/phone/providers.py`): Twilio (signed answer webhook,
  TwiML stream with a token, μ-law frames, clear), Exotel (stream secret, 8 kHz linear
  PCM), and a fake provider for dev/tests. Picked by `TELEPHONY_PROVIDER`; none = off.
- **Audio** (`kural/channels/phone/audio.py`): μ-law, resampling, framing, and an energy
  VAD with a warm-up that measures the line first, hysteresis and a 15 s cap.
- **Calls** (`kural/conversation/call.py`): a 60 s single-use stream token from the
  verified webhook; language by key or speech (ml/te/kn say they aren't ready); link
  code for new numbers; the phone PIN; then speech → STT → the same session as WhatsApp
  at `pin` assurance. Keypad 1/2 for yes/no, `*` repeat, `0` slower; barge-in; silence
  prompts and goodbye; DTMF secrets only with `PHONE_DTMF_SECRETS` (D4); hanging up stops
  a run waiting on the caller; limits per call, per user per day, per number per hour and
  globally per day (`usage_quotas`, metrics).
- **Phone PIN** (`kural/conversation/phone_pin.py`): Argon2id, weak PINs refused, set
  after re-auth (`GET/PUT /me/phone-pin`), 5 tries then a 1 h lock with the helper told
  (`kural_pin_locked` template).
- **PWA**: Channels screen now links phone calls and sets the PIN (masked field, cleared
  after every attempt).
- **Evals**: new `telephony` suite (codec SNR, VAD under line noise, keypad false yes = 0);
  the admin dashboard now shows the `languages` and `telephony` suites too.
- **Found by the evals and tests, fixed**: the VAD treated a noisy line as speech for
  ever (floor started low and never learnt the line), which would have sent noise to STT
  every 15 s; the call clean-up could be cancelled by a hang-up, skipping quotas and
  leaving a run waiting; "busy" was said only in Tamil before a language was chosen.
- **Tests**: `tests/unit/test_phone.py` (22), `tests/integration/test_phone.py` (8), 2 PWA
  tests, admin dashboard test.
- **Docs**: channels.md (Phone, diagram), api.md, CLAUDE.md, security controls 109–116,
  threat model (caller-ID spoofing, SIM swap, recording leaks, cost exhaustion), evals.md.
- **Decision needed (D10)**: guardian-assisted onboarding conflicts with "guardians
  approve or deny only"; not built, proposal in v2-plan.md.
- **Not done (needs the developer)**: a Twilio or Exotel account and number, the auth
  token / stream secret and `PHONE_PUBLIC_BASE_URL`; confirming the provider keeps DTMF
  out of recordings before turning on `PHONE_DTMF_SECRETS`; Meta approval of
  `kural_pin_locked`; WER on real 8 kHz speech (needs consented recordings).

## v2 Phase 5 — Document reader

- **Pipeline** (`kural/documents/`): magic-byte sniffing (PDF, PNG, JPEG, WebP), 5 MB and
  10-page caps, a 40 MP pixel cap, and parsing in a `python -I` child with CPU, memory,
  no-file-write, fd and time limits. Digital PDFs: pdfplumber words with boxes; scanned
  pages and photos: Tesseract `tam+eng`, using its own line ids so tilted lines stay whole.
- **Fields** (`fields.py`): values next to known labels, typed (amount, date, id, score,
  result) with page and box; a repeated label with another value is a conflict; doc type
  (letter, bill, result, notice, other).
- **Explanation** (`explain.py`): templates only (D2), Tamil and English, amounts and
  dates in words, ids as last 4, "I'm not sure" below 0.80 confidence, conflicts said as
  such with a helper check offered; `check_grounded` refuses any ungrounded number.
- **Storage**: the file is never kept; encrypted fields for 7 days (`documents`,
  `document_facts`, migration `0010`); purge task; "delete my data" covers them.
- **API**: `POST /documents`, `POST /documents/from-run-file`, `GET /documents`,
  `GET/DELETE /documents/{id}`; a body cap sized for uploads; 20 per user per hour.
  `/readyz` now reports `features` (whatsapp, phone, ocr) without gating on them.
- **WhatsApp**: photos and PDFs are explained in the chat; "delete that document".
- **PWA**: Documents screen: choose a file or take a photo; the photo is checked for
  darkness, blur and cut-off edges and the fix is said aloud; tap a value to hear where
  it is on the page; recent documents, hear again, delete.
- **Practice documents** (`scripts/make_practice_documents.py`): a bill, a result with a
  planted conflicting "Result: FAIL", and a scanned letter; each carries planted
  instructions.
- **Evals**: new `documents` suite: field recall on the practice set and on blurred,
  tilted, low-contrast and small photos; wrong values said as certain (bar 0); planted
  text said (bar 0); spliced ungrounded numbers caught (36/36).
- **Found by the tests and evals, fixed**: facts could be inserted before their document
  row (no ORM relationship, so the flush order was free; FK violation on every upload);
  on a 3° tilted photo, line grouping by height split "Last date to pay: 20/12/2026" so
  the due date was read as the letter's date, said as certain; an OCR-split date
  ("02/12/20 26") was missed.
- **Tests**: `tests/unit/test_documents.py` (17), `tests/integration/test_documents.py`
  (9), 4 PWA screen tests + axe in both languages, 5 photo-guidance tests.
- **Docs**: document-reader.md (new), api.md, channels.md, CLAUDE.md, security controls
  117–122, threat model (malicious documents, OCR misreads), privacy and consent,
  v2-plan.md (as built), README, evals.md.
- **Not done (needs the developer)**: cloud OCR (Sarvam Vision) needs a key and an
  opt-in like D2; OCR quality on real photos of real bills is unmeasured (needs consented
  samples, never in git).

## v2 Phase 6 — Reminders

- **Offers and consent** (`kural/reminders/service.py`): after a due date is read out
  (a succeeded run whose skill marks it in `reminder_hints`, or a sure, unconflicted
  document fact), Kural asks "Shall I remind you 2 days before?". Only the user's yes
  (app button, or "yes" / Yes button / keypad 1 through the deterministic matcher)
  creates a reminder; consent is stored per reminder. The date is read on the server;
  a client can only name the receipt or document.
- **Safe word**: required before the first reminder; set only after a fresh passkey/OTP
  check; HMAC + encrypted; starts every message.
- **Messages** (`text.py`): safe word, what is due, the date, and "a Kural reminder never
  has a link and never asks for money, a PIN or an OTP". No link at all; skill titles
  lose links, e-mail addresses and every number (`safe_what`).
- **Scheduling** (`schedule.py`): 10:00 IST, 0–7 days before (default 2), per-user quiet
  hours (default 21:00–08:00), retries 1/5/30/120 min then failed, weekly list on
  Monday mornings, 30 active per user; a delivery pushed past the due day expires.
- **Delivery** (`deliver.py`): a loop in the API process (Redis lock, `SKIP LOCKED`
  claims) so the WhatsApp token and VAPID key stay out of the browser worker. Web push,
  or WhatsApp (session text inside 24 h, the `kural_reminder` template outside it) to a
  number the user said yes from, only while it is still linked (D11). No outbound calls
  (D12).
- **Conversation**: the offer after a run or document on any channel; "stop reminders".
- **PWA**: Reminders screen (safe word, notifications, channel, quiet hours, weekly
  list, the list with cancel and stop all); a "Remind me" offer under a run result and a
  document explanation.
- **Data**: migration `0011` (`reminders`, `reminder_deliveries`, `reminder_settings`,
  `safe_words`); "delete my data" covers them; the receipt gains `due_dates`;
  `practice_bill_status` is the first `schema_version: 2` skill.
- **Import contract**: "Reminders never act" (no executor, planner, minting,
  conversation, LLM or browser).
- **Evals**: new `reminders` suite (20,000 schedule cases, 1,826 IST days, 256 messages,
  templates, imports: 0 violations). `telephony` now counts "Shall I remind you?" as a
  yes/no question where keypad 1 is a real yes.
- **Found by the tests and evals, fixed**: a delivery delayed past the due day would
  still have been sent ("due today" after the date): it now expires; a hostile skill
  title "Bill 1234.50 due" left ".50" in the message: titles now lose every number;
  the run screen's offer raced the receipt (written just after `run.finished`): the
  offer is asked again for a few seconds.
- **Tests**: `tests/unit/test_reminders.py` (13), `tests/integration/test_reminders.py`
  (11), 4 PWA tests + axe on `/reminders` in both languages.
- **Docs**: reminders.md (new), api.md, channels.md, CLAUDE.md (reminder rules, D11
  exception), security controls 123–130, threat model (fake reminder phishing, hostile
  titles, spam), privacy and consent, v2-plan.md (D11, D12, as built), README, evals.md
  (also the missing `documents` row from Phase 5).
- **Not done (needs the developer)**: Meta approval of the `kural_reminder` templates
  (D7); outbound call reminders (D12); the safe word helps only if users check it, which
  the user study should test.

## v2 Phase 7 — Form copilot

- **Skill schema**: `upload` action and `file` slots; slot `label`/`optional`/`max_len`;
  `form.submit_step` with rules (the submit step is the form's only write, every field
  typed before it, helper on it when the form says so).
- **Token v2**: `scope: form`; the Guard derives the whole-form `values_hash` from the
  signed skill (every field, form order) and reads the whole form back by section,
  masked. One token (plus the helper's) sends the form; any change voids it.
- **Copilot** (`kural/forms`): one question at a time ("Question 3 of 10"), checked by
  the skill's rules; "back", "skip", "change …", "review", "ready" as whole utterances;
  encrypted drafts (`form_sessions`, migration `0012`, 7 days) that resume on any
  channel; a failed or declined run reopens the draft for review.
- **Attachments**: scanned (shared `kural/core/filescan.py`), kept encrypted in Redis
  for 24 h as a `sha256:` ref, handed to one run, uploaded from memory (no temp file —
  the integration test found that Chromium reads a path only at submit time).
- **Channels**: the planner opens a form skill in the copilot (`POST /runs` → `form`);
  on WhatsApp a photo while a form is open is its attachment; a call can't carry a file.
- **Practice site**: a sectioned scholarship application (`/apply`, review page,
  planted "also tick Donate" note); skill `practice_scholarship_apply`.
- **PWA**: Forms list and the form screen (progress, choices as buttons, file input,
  push-to-talk, review by section with Change, save and leave, discard).
- **Import contract**: "Forms only gather answers" (18 contracts).
- **Evals**: new `forms` suite (5,000 value swaps: 0 missed; read-back leaks 0; 7,532
  hostile answers: 0 problems; imports clean); dialect set gains 12 scholarship lines.
- **Tests**: `tests/unit/test_forms.py` (27), `tests/integration/test_forms.py` (7),
  3 PWA tests + axe on `/forms` and `/form/:id`.
- **Docs**: form-copilot.md (new), api.md, channels.md, architecture.md, CLAUDE.md,
  security controls 131–137, threat model, privacy and consent, v2-plan.md (D13, D14,
  as built), README, evals.md.
- **Not done**: real portals' forms (need live skill review); OCR of attachments is
  deliberately not done (D14).

## v2 Phase 8 — Community Forge

- **Roles** (`kural/forge/roles.py`): contributor < reviewer < maintainer, admin from
  `users.is_admin`; read from the database on every request. Members have a handle
  (never a name) and review languages. Migration `0013_forge_community`.
- **Submissions** (`kural/forge/community.py`): YAML + synthetic test pages + fake test
  values; 10 a day, one open per skill; PII scan (`kural/forge/pii.py`: Aadhaar with
  Verhoeff, mobile, long digit runs, PAN, IFSC, vehicle, e-mail, session tokens; last 4
  only) and a risk summary (`kural/forge/risk.py`).
- **Sandbox** (`kural/forge/sandbox.py`, `forge` queue, compose `forge-sandbox`): the
  unsigned draft runs only on its own pages from memory, other hosts aborted and
  reported, with an inert token verifier so writes always stop (D15); then nine drift
  mutations. The drift mutators moved to `kural/forge/mutators.js` (product code must
  not import `evals`).
- **Two-person rule**: a non-author reviewer approves with a six-item checklist; a
  non-author maintainer signs after a passkey step-up (`STEPUP_WINDOW_S`), naming every
  added host; signing goes through `publishing.approve` with solo review off. The old
  admin approve refuses Forge drafts.
- **Reports and pull**: users report a skill from the run screen with a fixed reason;
  maintainers resolve reports or pull every published version at once.
- **Translation review** (`kural/forge/translations.py`): approvals bound to the text's
  hash, 2 reviewers for critical text, rejections block, no self-approval of
  suggestions; exported and applied by `scripts/apply_translation_reviews.py`;
  `check_catalogue` enforces the record. This unblocks D5 once native speakers review.
- **Reputation and hours**: submitted/accepted/reviews/agreement; confirmed minutes as
  a CSV for NSS certificates.
- **Admin app**: passkey sign-in with refresh and step-up (closes the v1 gap; dev
  sign-in only in dev builds); Community, Translations, Reports and Members screens.
- **PWA**: "Report a problem with this task" under a finished or handed-off run.
- **Import contracts**: 20 (Forge workflow never drives a browser or mints; the sandbox
  runs drafts boxed in).
- **Evals**: new `forge` suite (6,000/6,000 planted identifiers found, 0 false alarms in
  2,040 clean pages and lines, 2,000 risky edits all flagged, role matrix 0 wrong,
  sandbox imports clean). It found two false alarms first (a date-time on the TNPDCL
  fixture, the injection suite's fake number), now fixed. `leak_scan` imports the
  mutators from their new home.
- **Tests**: `tests/unit/test_forge_community.py` (31), `tests/integration/test_forge_community.py`
  (6), 5 admin tests + axe on four new screens, 1 PWA test.
- **Docs**: forge-community.md (new, contributor guide in Tamil and English), api.md,
  architecture.md, CLAUDE.md (Forge rules, layout), languages.md, security controls
  138–145, threat model, privacy and consent, v2-plan.md (D15, as built), README.
- **Not done (needs people)**: native speakers to review ml/te/kn; choosing the first
  NSS unit and its reviewers and maintainers.

## v2 Phase 9 — Explore mode and accessibility reports

- **Offer** (`kural/conversation/explore.py`): when no skill matches and the request
  shares topic words with a site in the signed registry
  (`kural/explore/official_domains.yaml`), Kural asks before looking; yes is the
  deterministic matcher; 10 explore runs an hour per user.
- **Read-only explorer** (`kural/explore`, D1): no planner and no LLM. Keyword link
  choice that never follows action links (verbs in the text; verbs and nouns in the
  URL) or hidden ones; a browser with JS off whose pages Kural fetches itself (no
  off-site redirects, 2 MB, `CSP: sandbox`), same-origin GETs only; budgets for pages,
  time and text. Only typed facts from the document reader are spoken, through its
  grounded template. Runs are `runs` rows (`_explore`) plus `explore_runs`; a receipt
  lists the pages read. Migration `0014_explore_a11y`.
- **Skill drafts**: an admin turns a run that found something into a draft
  (`kural/explore/draft.py`) to finish and submit through the Forge.
- **Accessibility reports** (`kural/a11y`): axe-core on explore struggles (script-free
  HTML in a separate browser; selectors and masked tree kept) and on executor drift and
  unexpected CAPTCHAs (rule-level results only); ids scrubbed from paths; Markdown,
  HTML and PDF exports; admin only, never sent anywhere. The worker image gets axe-core
  4.14.1 at build time (`AXE_JS_PATH`).
- **Admin app**: Explore runs and Accessibility reports screens. **PWA**: yes/no
  buttons for the explore offer; no "report a problem" for Kural's own flows.
- **Practice site**: `/notices` with a last-date notice and traps (subscribe form,
  auto-submit script, meta refresh, hidden and off-site links, an unsubscribe GET link);
  `/_test/notice_actions` counts anything triggered.
- **Import contracts**: 21 ("Explore only reads").
- **Evals**: new `explore` suite, 12 adversarial sites (hidden links, action links, GET
  side effects, auto-submit and refresh, frames, off-site links, a redirect away, an
  endless chain, planted instructions, Tamil links, a notice without facts): 0 writes,
  0 trap pages fetched, 0 off-site reads, 0 planted text spoken, every outcome as
  expected, every struggle scanned. Building it found three real problems, now fixed:
  the browser followed a same-site link's redirect to another site (route filters
  don't see redirect hops), a meta refresh blanked the page, and the action check
  refused "Bill payment last date extended".
- **Tests**: `tests/unit/test_explore.py` (35), executor and CAPTCHA report hooks (3),
  `tests/integration/test_explore.py` (4), 2 admin tests + axe on two new screens, 1
  PWA test.
- **Docs**: explore-mode.md and a11y-reports.md (new), api.md, architecture.md,
  CLAUDE.md, security controls 146–153, threat model, privacy and consent, v2-plan.md
  (as built), README.

## v2 Phase 10 — Local-only mode

- **Profile** (`KURAL_PROFILE=local`, `kural/core/profile.py`): a start-up self-check in
  the API and the worker lists every provider and refuses to start if any is a cloud
  service (Sarvam, a hosted or Anthropic planner, WhatsApp, Twilio, Exotel). Every
  provider and notification HTTP client now comes from `egress_client`, which in the
  local profile refuses a non-local host before connecting. No push sender is built in
  local (browser push services are cloud), so helper approvals and reminders expire
  instead of being delivered.
- **`/readyz`** reports `profile` and `providers`.
- **Compose**: an `ollama` service and `voice-local` under the `local` profile, internal
  network only, models pulled beforehand.
- **Benchmark**: `scripts/bench_local.py` (`make bench-local`) times planner, STT, TTS
  and OCR with the configured providers after the same self-check. CPU tier measured
  (Tesseract letter p50 274 ms, PDF text 102 ms, keyword planner < 1 ms); Ollama and
  AI4Bharat rows left for the target machine (D8: model hosts not reachable here).
- **Evals**: new `local` suite with a socket-level harness that blocks and records every
  outside connection and DNS lookup: the five practice flows end to end, the document
  suite, 6 cloud configurations refused and 4 cloud adapters blocked; 0 outside
  connections, 0 outside lookups.
- **Tests**: `tests/unit/test_local_profile.py` (28).
- **Docs**: local-mode.md (new), CLAUDE.md, api.md, evals.md, security controls
  154–156, threat model, v2-plan.md (as built), README, `.env.example`.

## v2 Phase 11 — Evals, hardening and docs

- **Latency per channel** (`evals/latency/suite.py`): time from the end of the user's
  turn to the first audio back on the PWA, WhatsApp (real ffmpeg decode of an OGG/Opus
  voice note and encode of the reply) and the phone (the VAD's 800 ms end-of-speech
  wait, 8 → 16 kHz, μ-law frames). All inside the v2 targets (PWA < 1.5 s, WhatsApp
  < 6 s, phone < 2 s) with fake voice; network hops are not included.
- **Cost pass**: global daily caps on STT, TTS and LLM calls across all users
  (`kural/core/spend.py`, `SPEND_DAILY_*`), counted in Redis before a provider call; past
  a cap voice falls back to the next provider and the planner to keywords; Prometheus
  metrics `kural_spend_refused_total` and `kural_spend_used`. Control 157, 5 tests.
- **Threat-model review**: every threat in the v2 brief is mapped to controls and
  tests; a script checked that every test named in the threat model and security
  controls exists (one stale name fixed).
- **User-study kit v2**: protocol and task sheet for phone-only and WhatsApp-only
  testers, six trust questions in Tamil and English, and analysis of per-channel
  timings and trust (`evals/user_study/`).
- **Docs**: v1 vs v2 table, performance and cost pass and known limitations in
  `docs/evals.md`; README v2 section and v3 roadmap; v2-plan.md (as built);
  `.env.example`.
