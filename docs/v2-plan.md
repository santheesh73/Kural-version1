# Kural v2 plan

v2 makes Kural reachable by **WhatsApp and a plain phone call**, and adds a document
reader, reminders, a form copilot, a community Skill Forge, three more languages,
local-only mode, accessibility reports and a read-only explore mode. Source: the v2
master prompt (2026-12-09). Baseline: `docs/v2-baseline.md`.

The v1 guarantees stay true on every channel and feature (`CLAUDE.md`, "The one rule").
v2 **reuses** the Guard, tokens, audit chain, redaction, secret path and browser sandbox;
nothing is duplicated or bypassed. Every new channel gets the v1 guarantee tests
(no token, wrong values, replay, guardian, secret canary, injection).

Cadence (as in v1): one branch and PR per phase. Each PR is squash-merged when CI is
green, and the app stays runnable after every phase. Each phase ends with format, lint,
type checks, all tests, the relevant evals, docs and a `docs/progress.md` entry.

## Decisions needed (conflicts and trade-offs)

The master prompt says to stop and explain where a requirement conflicts with a v1
guarantee or can't be met. These are the cases. Each has a **proposed default**, which
I'll build unless you say otherwise. Nothing here blocks Phases 0–2.

| # | Conflict | Why | Proposed default |
|---|---|---|---|
| D1 | **Explore mode (6.11)** vs "the LLM proposes, never acts", "page content never reaches the planner" and "the executor runs only signed skills" | A browsing agent that picks its next step from page content is a model acting on untrusted text, running steps nobody signed. | A separate **explore runner**, not the planner and not the step engine. Its only actions are `goto` (a link found on a registry domain), `scroll` and `read`; no write action exists in its code. Its next link comes from a deterministic keyword match, or optionally a model that only picks an **index from a closed list** of link names in the masked accessibility tree (the pattern repair's LLM proposer already uses). It never sees personal data and never types. Domains come from a **maintainer-signed registry**, also enforced by the proxy. Output to the user goes only through the grounding validator. This is a narrow, explicit exception to "only signed skills", for read-only navigation. |
| D2 | **Document LLM summaries (6.4)** vs "never send full PII to an LLM" | Bills and letters carry names, account numbers and addresses. A cloud summariser would receive them. | The explanation is **template-only by default**: doc type plus grounded fields read by template. An LLM summary is opt-in per deployment, runs over **masked text** (extracted fields and digit runs replaced by placeholders, as the planner does), with the grounding validator after it. With `KURAL_PROFILE=local` it uses the local LLM. Names and addresses in free text can't be fully detected (a known v1 gap), so the cloud summary stays off by default. |
| D3 | **WhatsApp PIN typed in chat (6.2, opt-in)** vs "never collect secrets in chat" (6.2 itself) | A PIN typed in WhatsApp stays in the chat history on the phone and passes through Meta. Anyone holding the unlocked phone can read it. | **Drop the opt-in.** WhatsApp write steps are confirmed on the PWA or by the Guardian, as the master prompt's default says. If you want the opt-in, it would be behind a per-user setting with a warning, and the PIN would be single-purpose (identity only, never a skill secret). |
| D4 | **Phone DTMF secrets (6.3)** vs "secrets: client → `POST …/secret` → Redis → GETDEL; no other path" | DTMF digits reach Kural through the telephony provider's webhook or media stream, not the PWA endpoint. | Not a weakening: both entry points call **one** `store_secret()` function (same Redis key, 30 s TTL, pending-step check, redaction registration). I'll update the CLAUDE.md rule to name the two entry points. Phone secrets are **off unless the provider adapter declares** that DTMF is excluded from recordings and transcripts; otherwise the run falls back to the Guardian. |
| D5 | **Languages DoD**: ml/te/kn "with reviewed confirmation and read-back text" vs "never ship unreviewed translations" | I can write drafts, but I can't provide native-speaker review. | ml/te/kn ship with machine-drafted strings and yes/no word lists marked `pending_review`, **blocked from use** by code until a reviewer approves them in the Forge (Phase 8). The DoD item is met only once you supply **native reviewers** for Malayalam, Telugu and Kannada. |
| D6 | **No credentials** for WhatsApp Cloud API, Exotel, Twilio or Sarvam (Vision, Saaras, Bulbul) | Adapters can't be checked against the live services. | Built against each provider's documented wire format with recorded/synthetic fixtures and fakes, as in v1. Marked "unverified" in docs until a key exists. CI never calls them. |
| D7 | **WhatsApp templates** must be approved by Meta | Reminders, link codes and guardian messages outside the 24-hour window need approved templates. | Template text (Tamil + English) is kept in the repo. Approval is your step; until then, out-of-window sends fail closed and fall back to web push. |
| D8 | **Local mode latency/hardware tiers (6.9)** | Measuring IndicConformer, Indic Parler-TTS, Ollama and Tesseract needs the models downloaded and, for the GPU tier, a GPU. | I'll measure the CPU tier here if the models can be fetched (each download host would need allow-listing). GPU numbers are left for you to fill in with `make bench-local`. |
| D9 | **Payments out of scope** vs v1's `practice_pay_bill` | The practice pay skill only demonstrates an irreversible step with a guardian on the fake site. | Keep it as a practice-only fixture. No real payment, banking or UPI skill will be written. The Forge allow-list approval will refuse payment domains. |
| D10 | **Guardian-assisted onboarding (6.1)**: the Guardian sets up the account and links the user's number, with the user's spoken yes on a call | v1's rule is that guardians approve or deny only, never start tasks or change values; creating an account and linking a number for someone else is both. And a "yes" on an unverified call is `channel` assurance, which never confirms anything. | **Not built in Phase 4.** A safe version needs an account the user owns from the start: the helper hands their phone to the user, who creates their own passkey (or OTP) on it, then removes it; the number is linked with a code, as now. Until you decide, people without the PWA are linked with help on someone's phone, by the user themselves. |
| D11 | **Reminders on WhatsApp (6.5)** vs "store numbers only as `ref_hash` + last 4" (Phase 3 rule) | To send a WhatsApp reminder Kural needs the number itself; a hash can't be messaged. | The number is stored **encrypted** (AES-GCM, `reminder:whatsapp`) in `reminder_settings`, only when the user says yes to a reminder in a WhatsApp conversation (never typed into the app), and **used only while it is still that user's active link**: each send re-checks the link and forgets the number if it was unlinked. "Delete my data" removes it. CLAUDE.md names this as the one exception. Without it, WhatsApp reminders aren't possible and only web push works. |
| D12 | **Outbound call reminders (6.5)** | Automated outbound calls in India fall under TRAI's commercial-communication rules (registration and scrubbing on the DLT platform) and need a telephony account; neither exists, and an unwanted robocall is exactly what scammers do. | **Not built.** Reminders go by web push or WhatsApp. The phone channel stays inbound-only. Revisit with a registered provider and a per-user opt-in. |
| D13 | **Form "continue to review" pages** vs "every write needs a token" | Many portals send all typed values to the server at "Continue"/"Save and continue" before a final submit. If that step is a read, the values reach the site before the user's yes. | A step that **creates or saves** anything on the site is a write and must be the form's `submit_step` (the schema allows exactly one write in a form). A "continue to review" that only shows the values back may be a read step; the skill's reviewers check which it is. The practice form's review page creates nothing. |
| D14 | **Uploads "through the document pipeline" (6.6)** | Reading a certificate by OCR would send personal documents through the parser for no benefit to the submission, and would tempt Kural to describe or reuse what it read. | Attachments are **scanned, not read**: type by magic bytes, 10 MB, no active PDF content. Each file field asks for exactly one file, so the user decides which file goes where; the token binds its SHA-256. The file lives encrypted in Redis for at most a day and reaches the browser from memory. |
| D15 | **Sandbox test runner for unsigned drafts (6.7)** | v1 lets the executor run only signed, published skills. Testing a submission *before* review means running an unsigned skill, which that rule exists to stop. | The sandbox is a separate path, not the executor's: a separate worker queue and container, only the submission's own pages served from memory, every other host aborted, DNS resolving nothing, no proxy or keys, and a token verifier whose private key was discarded, so a write can never happen. Its result is advice for the reviewer; publishing still needs the two-person review and server-side signing. |

## Phases

### Phase 0 — Baseline audit and v1 gap fixes
- `docs/v2-baseline.md`: test/eval results, what works, gaps, doc–code deviations.
- Fix the deviations (API reference, architecture, CLAUDE.md locator rule, stale
  comments) and anything the baseline run finds.
- This plan.

### Phase 1 — Conversation Engine and channel abstraction
- `kural/conversation/`: a channel-agnostic state machine (`listening → planning →
  clarifying → running → confirming → secret → guardian → result`) wrapping the existing
  `kural.dialog` and run lifecycle. Each turn takes a `ChannelMessage` and returns
  outputs.
- `kural/channels/base.py`: `ChannelAdapter` protocol (`receive`, `send_text`,
  `send_audio`, `request_confirmation`, `request_secret`, `capabilities`); `fake.py` for
  tests.
- The PWA adapter maps the existing REST/WS API onto the engine. **The PWA's behaviour
  must not change**: the existing E2E, integration and unit tests are the proof.
- Contracts: `ChannelMessage`, `ChannelIdentity`, `Capabilities`; regenerate TS types.
- `store_secret()` (D4) in `kural/conversation/engine.py`, used by `POST …/secret` and
  by the phone channel's DTMF secret path. (Built there rather than in `kural/guard`, so
  the guard package stays free of Redis run-channel keys.)
- Migration `0007_channels`: `channel_identities`, `phone_pins`, `channel_messages`
  (metadata plus encrypted content refs with TTL), `usage_quotas`.
- Guarantee tests run through the fake channel.

### Phase 2 — Languages foundation
- `Multilingual` type (`ta`, `en` required; `ml`, `te`, `kn` optional, each with a
  review status). i18n for five languages; a translation status registry. Unreviewed
  confirmation or read-back text **can't be selected at runtime** (code check plus test).
- Per-language yes/no word lists and negations for the confirm detector, number
  normalisation and number speech for ml/te/kn, and per-turn language detection with a
  user override.
- Skill schema v2 (`languages[]`, multilingual `speak`, `reminder_hints`,
  `contributors[]`, `reviewers[]`, `test_fixtures[]`, `form`, `explore_origin`). v1 skills
  load with defaults: `schema_version` is checked and the v1 → v2 migration is tested.
- Migration `0008_languages`: `skill_translations`.
- Evals: ml/te/kn manifests (about 100 each, text only); confirm-detector
  precision/recall per language, with a pass bar of **0 false yes**.

### Phase 3 — WhatsApp channel
- `kural/channels/whatsapp/`: webhook GET verification, `X-Hub-Signature-256` check,
  message-ID dedupe, media download (size/type limits, sniffing, encrypted with TTL),
  OGG/Opus → PCM transcode, outbound text and TTS voice notes, interactive Yes/No
  buttons, the 24-hour window and templates (`templates/`, ta + en).
- Linking: `POST /me/channels/link-code` (passkey session) → the user sends the 6-digit
  code from WhatsApp → `channel_identities` binds a hash of `wa_id`. Unlink by voice or
  from the PWA.
- Secret steps send a signed, single-use, 5-minute PWA link, or offer Guardian help.
  Write steps are confirmed on the PWA or by the Guardian (D3). A button press or a "yes"
  goes to the same deterministic matcher and token flow.
- PWA: Channels screen, and a secure secret page opened from a link.
- Tests: signature, replay, window and template logic, transcoding; guarantee tests
  over WhatsApp, including a secret canary in provider payloads.

### Phase 4 — Phone channel (IVR)
- `kural/channels/phone/`: provider interface, Exotel and Twilio adapters selected by
  env, and a fake. Webhook signatures; a media-stream WebSocket with 8 kHz μ-law ↔ PCM,
  streaming STT, barge-in, silence handling, DTMF (`*` repeat, `0` slower, `1` yes,
  `2` no, 1–5 language choice).
- Phone PIN: Argon2id, DTMF only, rate limit, lockout, Guardian alert. It's needed
  before any personal data or write step.
- DTMF secrets go through `store_secret()`, only if the adapter guarantees they are
  excluded (D4). No recording by default. Cost controls: maximum call length, daily
  minutes per user, per-number rate limit, global spend guard (metrics).
- Evals: an 8 kHz dialect set (resample + μ-law + noise), WER when audio exists, DTMF
  tests.

### Phase 5 — Document reader
- `kural/documents/`: sniffing, page limit, decompression-bomb guards, and parsing in a
  separate resource-limited worker queue. Digital PDF text (`pdfplumber`/`pymupdf`)
  first; OCR (Tesseract `tam+mal+tel+kan+eng`, Sarvam Vision adapter) only for images
  and scans.
- Typed field extraction with page and position grounding; doc-type classifier.
- **Grounding validator**: no digit run in spoken output that isn't an extracted field.
  Low-confidence fields are spoken as "I'm not sure, it looks like…". The explanation is
  template-only by default (D2).
- Documents can never start runs, reminders or messages. Retention 7 days; "delete
  that document" works.
- PWA: upload, camera with spoken framing guidance (edge and blur checks), an
  explanation view with value provenance.
- Migration `0009_documents`. Practice documents: bill, result, scanned letter, each
  with embedded injection text. Evals: field precision/recall; the validator catches
  100% of injected ungrounded numbers.
- *As built*: migration `0010_documents` (0009 went to channel links). Parsing runs in a
  limited child process of the API (same limits, answered in one request) rather than a
  separate queue. OCR is Tesseract `tam+eng` only: ml/te/kn models come with their
  native review (D5). `pymupdf` and the Sarvam Vision adapter are not used: pdfplumber
  covers digital PDFs, and cloud OCR would send photos of bills to a third party, so it
  waits for a key (D6) and an opt-in like D2.

### Phase 6 — Reminders
- `kural/reminders/`: proposals only from `reminder_hints` extracts and document facts,
  created after the user's spoken yes (consent per reminder). Celery beat with
  idempotent jobs, locks, retry with backoff, IST quiet hours (21:00–08:00), cancel
  by voice, weekly digest.
- Delivery by WhatsApp template, web push, or an outbound call (only if enabled).
  Messages carry the user's **safe word** (stored hashed for checking, encrypted for
  speaking) and never a link outside official domains. Reminders never run a write
  step.
- Migration `0010_reminders`: `reminders`, `reminder_deliveries`, `safe_words`.
- *As built*: migration `0011_reminders` (adds `reminder_settings`: channel, quiet
  hours, weekly list, encrypted push subscription and WhatsApp number, D11). The sender
  is a loop in the **API process** with a Redis lock and `FOR UPDATE SKIP LOCKED`
  claims, not Celery beat: it needs the WhatsApp token and the VAPID key, which stay
  out of the browser worker. Reminders carry **no link at all**, not even an official
  one. A delivery pushed past the due day expires unsent. Outbound calls are not built
  (D12). Practice skill `practice_bill_status` is the first `schema_version: 2` skill,
  with `reminder_hints: [due_date]`.

### Phase 7 — Form copilot
- Skill `form: {fields, sections}`; `kural/forms/` with one question at a time, per-field
  validation, read-back, "go back", "skip" and "change X". Drafts are encrypted with
  expiry and resume on any channel.
- Token v2 `scope: form`: `values_hash` over all fields in canonical order. Any change
  after the final read-back invalidates it. Guardian approval is on by default for long
  or sensitive forms. Uploads go through the document pipeline, with the user confirming
  which file goes where.
- Practice multi-field form (sections, upload, review page) and a practice skill.
- Migration `0011_forms`. Token tests: no token, value swap, partial change, replay,
  guardian.
- *As built*: migration `0012_forms` (`form_sessions`). `kural/forms/` (copilot state
  machine + drafts service; import contract "Forms only gather answers"). Token
  `scope: form` is derived by the Guard from the signed skill; a form's submit step is
  its only write (schema rule). `guardian_required` is per form (on for the practice
  form) rather than a field count. Uploads are scanned, not read (D14), held encrypted
  in Redis and handed to Chromium from memory. "Continue to review" pages: D13. Drafts
  resume across the app, WhatsApp and phone (phone can't take files). Practice skill
  `practice_scholarship_apply`; new `forms` eval suite.

### Phase 8 — Community Forge
- RBAC roles `contributor`, `reviewer`, `maintainer`, `admin`, enforced server-side.
- **Admin-app passkey sign-in** (closes the v1 gap), with step-up for signing.
- Two-person rule: a reviewer and a maintainer, neither of them the author. Signing by
  maintainers only, through the existing `kural.skills.publishing`.
- Sandbox test runner: fixtures plus the drift fuzzer in an isolated worker, with
  results attached to the review. Allow-list changes need maintainer approval. The diff
  highlights allow-list, risk and secret changes.
- PII scanner for fixtures; translation review (unblocks D5); reputation; NSS hours
  export; report-a-skill; emergency pull.
- Migration `0012_forge_community`.
- *As built*: migration `0013_forge_community` (`forge_contributors`, `forge_roles`,
  `forge_submissions`, `forge_reviews`, `forge_reports`, `translation_reviews`).
  `kural/forge/{community,sandbox,pii,risk,roles,translations}.py`; API
  `kural/api/routers/forge.py`. The sandbox runs unsigned drafts boxed in (D15) on a
  `forge` queue (compose `forge-sandbox`); the drift mutators moved into
  `kural/forge/mutators.js` so product code doesn't import `evals`. Signing goes
  through `publishing.approve` with solo review off; a passkey step-up
  (`STEPUP_WINDOW_S`) on the session; the admin app signs in with passkeys. Translation
  approvals are bound to the text hash and applied by
  `scripts/apply_translation_reviews.py`. New `forge` eval suite.

### Phase 9 — Explore mode and accessibility reports
- `kural/explore/` per D1, with a signed `official_domains.yaml`. Step, time and token
  budgets. A successful run becomes a draft skill in the Forge.
- `kural/a11y/`: axe-core plus the masked accessibility tree on repair, CAPTCHA handoff
  or explore struggles. Reports in Markdown, HTML and PDF, with no personal data.
- Migration `0013_explore_a11y`. Practice explore pages with tempting submits; eval
  bar: 0 write actions.
- *As built*: migration `0014_explore_a11y` (`explore_runs`, `a11y_reports`).
  `kural/explore/{registry,navigator,browse,reader,runner,task,draft}.py`,
  `kural/a11y/{axe,report,store}.py`, `kural/conversation/explore.py` (offer and
  answer), `kural/api/routers/explore_admin.py`. D1 as decided, with deterministic
  keyword link choice only (no optional model); no scroll action is needed because the
  reader reads the whole page's rendered text. Kural fetches each page itself so
  redirects can't leave the site and pages are served under `CSP: sandbox`. The
  registry is signed with the skill key under its own envelope. Explore output goes
  through the document reader's typed facts and `check_grounded`. Executor drift and
  CAPTCHA handoffs also make (rule-level) accessibility reports. Successful runs become
  Forge drafts. The token budget in the brief doesn't apply (no model). New `explore`
  eval suite (12 adversarial sites).

### Phase 10 — Local-only mode
- `KURAL_PROFILE=local`: Ollama planner, local STT/TTS/OCR. A startup self-check lists
  the providers and refuses to start if any cloud adapter is enabled; cloud adapters
  also raise if called.
- A network-blocking test harness. `docs/local-mode.md` with hardware tiers and
  measured latency (D8).
- **As built:** `kural/core/profile.py` (self-check + `egress_client` guard, used by every
  provider and notification client); `/readyz` shows the profile and providers; an
  `ollama` compose service (profile `local`, internal network, models pulled
  beforehand); `scripts/bench_local.py` (`make bench-local`); the `local` eval with a
  socket-level network-blocking harness. No migration. D8: the model hosts aren't
  reachable from the build environment, so only the CPU tier for OCR and the keyword
  planner is measured; the Ollama and AI4Bharat rows are left for `make bench-local`.
  In the local profile, helper approvals and reminders can't be delivered (push and
  WhatsApp are cloud) and expire.

### Phase 11 — Evals, hardening and docs
- All suites, plus per-channel latency (PWA < 1.5 s, WhatsApp < 6 s, phone < 2 s to
  first feedback), the v1 vs v2 table, threat-model review, a performance and cost pass,
  the user-study kit v2 (phone-only and WhatsApp-only users), and the README v2 section.
- **As built:** time to first audio per channel in the `latency` suite (real ffmpeg,
  VAD wait and μ-law work; network hops left out); the v1 vs v2 table in
  `docs/evals.md`; a threat-model review (every threat in the brief mapped; every test
  the threat model and security controls name checked to exist, one stale name fixed);
  a cost pass adding **global daily caps on STT, TTS and LLM calls**
  (`kural/core/spend.py`, control 157); the study kit v2 (`protocol_v2.md`,
  `task_sheet_v2.md`, `trust_questions.md`, per-channel and trust analysis); the README
  v2 section and v3 roadmap. No migration.

## New files and docs (summary)
`kural/{conversation,channels/{whatsapp,phone},documents,reminders,forms,explore,a11y}`,
`kural/guard/secrets.py`, migrations `0007`–`0013`, `practice_site` additions (form,
documents, explore pages), `evals/{languages,telephony,documents,explore}`, and
`docs/{v2-baseline,v2-plan,channels,document-reader,reminders,form-copilot,
forge-community,languages,local-mode,explore-mode,a11y-reports}.md`.

## Risks
| Risk | Mitigation |
|---|---|
| The Phase 1 refactor changes PWA behaviour | Tests first; the existing E2E, integration and unit suites must pass unchanged |
| Provider wire formats are wrong (no keys) | Documented formats, recorded fixtures, adapters marked unverified, a live opt-in check script |
| Telephony audio quality hurts Tamil STT | 8 kHz eval set; DTMF fallbacks for yes/no and language |
| Caller-ID spoofing or SIM swap | Phone PIN before personal data; Guardian alert on lockout; no write steps without PIN plus token |
| Fake reminder phishing | Safe word; official-domain links only; reminders never act |
| Malicious community skills | Two-person rule, maintainer signing, allow-list approval, sandbox runner, PII scan |
| Unreviewed translations | Blocked in code until reviewed (D5) |
| Cost exhaustion | Per-user and per-channel quotas, global spend guards, metrics alerts |
| Heavy local models | Optional compose profile; CI uses fakes plus the network-blocking harness |

## Open questions for you
1. D1–D3: accept the proposed defaults?
2. Native reviewers for Malayalam, Telugu and Kannada (D5).
3. Which telephony provider you'll actually use first (both adapters get built).
4. WhatsApp Business account, phone number ID and templates, whenever available (D6/D7).
