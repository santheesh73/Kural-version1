# Architecture

```mermaid
flowchart LR
  subgraph Client
    PWA[PWA: push-to-talk, announcer,<br/>confirm, secret entry, receipts]
    ADM[Admin: Skill Forge<br/>passkey sign-in, community review]
  end
  subgraph API["API process (FastAPI) — holds Guard private key"]
    PL[Planner<br/>pure: utterance+catalog → proposal]
    GU[Guard<br/>confirm matcher · read-back · mint tokens · policy · scam shield]
    RC[Receipts / replay]
  end
  subgraph Worker["Executor worker (Celery) — public keys only, own DB role, no JWT secret"]
    EX[Step engine]
    BR[Chromium<br/>fresh context per run]
  end
  PWA -- REST / WS --> API
  ADM -- REST --> API
  API -- send_task run_skill --> R[(Redis<br/>queue · events · tokens · secrets 30s)]
  R --> EX
  EX --> BR -- HTTP(S)_PROXY --> SQ[Squid<br/>ACL from signed skills] --> SITE[Allow-listed site]
  API --> DB[(Postgres<br/>ciphertext PII · append-only audit)]
  EX --> DB
```

## Components
| Component | Path | Notes |
|---|---|---|
| Contracts | `kural/contracts` | Pydantic source of truth; TS generated into `apps/*/src/generated`. |
| Planner | `kural/planner` | Pure: `KeywordPlanner` / `LLMPlanner(LLM)` / `FallbackPlanner`; PII placeholdering, forced tool call, strict validation (see `docs/planner.md`). |
| LLM adapters | `kural/llm` | OpenAI-compatible (Groq), Anthropic, Ollama; injected into the planner at startup; API process only. |
| Dialog | `kural/dialog` | One question at a time: confidence bands, saved-value offer (last4), skill `ask`; deterministic yes/no. State encrypted in Redis by the API. |
| Guard | `kural/guard` | tokens (verify), minting (API only), confirm, readback, policy, scam shield, allow-list. |
| Crypto | `kural/crypto` | versioned `KeyRing`, AES-256-GCM field encryption (HKDF per field), skill signing. |
| Audit | `kural/audit` | HMAC-chained log (the key is derived from the server pepper, `detail` is inside the hash); DB trigger forbids UPDATE/DELETE/TRUNCATE; the API's database role is not the schema owner; the chain's head is published outside the database (`kural/audit/anchor.py`). |
| Skills | `kural/skills` | loader verifies signature → schema → egress ACL; repository re-verifies on load. |
| Executor | `kural/executor` | Celery task, browser runner, semantic-only driver, step engine, typed extractors. |
| Receipts | `kural/receipts` | receipt model + "what did you do?" replay built from recorded actions. |
| Guardian | `kural/guardian` | pairing, signed helper links, Web Push + WhatsApp delivery (see `docs/guardian.md`). |
| Profile | `kural/core/profile.py` | `KURAL_PROFILE=local`: start-up self-check refuses cloud providers; `egress_client` refuses public hosts at call time (see `docs/local-mode.md`). |
| Explore / a11y | `kural/explore`, `kural/a11y` | read-only explore runs on signed registry sites (open and read only, grounded facts); accessibility reports from axe-core (see `docs/explore-mode.md`, `docs/a11y-reports.md`). |
| Repair / Forge / publishing | `kural/repair`, `kural/forge`, `kural/skills/publishing.py`, `kural/executor/probe.py` | locator proposals from masked snapshots, fresh-context re-check, recordings → drafts, two-person review with server-side signing (see `docs/skill-forge.md`). |
| Auth | `kural/auth` | passkeys (WebAuthn), OTP fallback, rotating refresh-token families, device binding, re-auth window. |
| Profile / consent | `kural/profile`, `kural/consent` | encrypted saved values (last 4 out only); versioned consent; erasure job. |
| Evals | `evals/` | injection pages, drift fuzzer, dialect set, latency, leak scan, user-study kit; never imported by product code (see `docs/evals.md`). |
| Conversation | `kural/conversation` | Channel-agnostic engine (v1 run logic: start, confirm, secret, cancel, Guard read-back) and the per-address turn state for non-PWA channels (see `docs/channels.md`). |
| Channels | `kural/channels` | Adapter protocol, identity hashing, fake WhatsApp/phone channels; I/O only (import contract). |
| Voice | `kural/voice` | STT/TTS interfaces, fakes, Sarvam + voice-local adapters, fallback chain, transcript normaliser, number speech, local commands (see `docs/voice.md`). API-only: the worker never handles audio. |

## Data flows

### Read task ("my bill")
1. PWA `POST /runs {utterance}` → planner proposes `practice_bill_status` (numbers in
   the utterance reach the model only as placeholders). The dialog offers the saved
   service number by its last 4 ("ending 9 0 1 2?"); on "yes" (`POST /runs` with the
   `dialog_id`) the run starts with no slot value: the executor reads the profile.
2. API encrypts proposed slots into `runs.slots_ciphertext`, audits `run.requested`,
   enqueues `kural.run_skill`.
3. Worker loads the published skill, verifies its signature and ACL, decrypts the profile
   slot just-in-time, opens a fresh Chromium context (egress filtered), runs steps, checks
   post-conditions and that the page is still on an allow-listed host after every step.
4. Extract steps parse page text into typed values (currency/date/number). Page text goes
   nowhere else — never to the planner.
5. `result.ready` (speech with PII as last4, digits spoken one by one) → `run.finished`;
   encrypted receipt stored (90-day expiry); audit events appended.

### Write task (token)
```mermaid
sequenceDiagram
  participant U as User (PWA)
  participant A as API / Guard
  participant R as Redis
  participant E as Executor
  E->>E: values = what was actually typed; values_hash = sha256(canonical)
  E->>R: pending{values_hash, requires}  (no read-back from the executor)
  E->>R: confirm.required
  A->>A: Guard: resolve values itself (encrypted run slots + profile), from signed skill
  A-->>U: confirm.required + Guard read-back (relayed over WS)
  U->>A: POST /confirm "ஆமாம்"
  A->>A: deterministic matcher → yes; Guard hash == executor hash? else refuse + stop
  A->>A: mint Ed25519 token(user, run, step, skill@ver, GUARD values_hash, nonce, exp 60s)
  A->>R: token
  E->>R: GETDEL token
  E->>E: verify sig, binding, expiry; recompute values_hash; SET NX nonce
  E->>E: click submit (only now)
```
"No" → decline key → `run.blocked`. Unclear → ask again (dialog stays open). Timeout,
bad signature, wrong values, replay → `run.blocked`, audited.

### Secret entry
`secret.required` → PWA secure field → `POST /runs/{id}/steps/{step}/secret`, or on a
phone call at PIN assurance the keypad digits (v2) → `engine.store_secret` (only
accepted while that step is pending) → Redis key with 30 s TTL → executor `GETDEL` → typed
into the page → reference dropped. Never logged (registered with the redaction filter as a
backstop), never in events, DB, receipts or planner input.

### Channels (v2)
Every channel shares the Conversation Engine; a channel only translates I/O. Details and
rules: [channels.md](channels.md).

```mermaid
flowchart LR
    PWA[PWA REST + WS] --> ENG
    WA[WhatsApp webhook<br/>Phase 3] --> GW
    PH[Phone webhook + media<br/>Phase 4] --> GW
    FK[Fake channel<br/>dev / tests] --> GW
    GW[Channel adapter<br/>verify, parse] --> ID{linked?<br/>ref_hash}
    ID -- no --> NL[say: not linked]
    ID -- yes --> SES[conversation.session<br/>turn state, assurance]
    SES --> ENG[conversation.engine]
    ENG --> DLG[Dialog + Planner]
    ENG --> GRD[Guard: matcher, read-back, mint]
    ENG --> SEC[store_secret → Redis 30 s]
    ENG --> Q[Celery → Executor]
    Q -- events --> SES
```

```mermaid
sequenceDiagram
    participant U as User (WhatsApp)
    participant S as session
    participant E as engine / Guard
    participant X as Executor
    X->>S: confirm.required (step)
    S->>E: with_guard_readback
    S-->>U: Guard read-back + "confirm in the app or with your helper"
    U->>S: [Yes] button
    S-->>U: "confirm in the app or with your helper" (no token: channel assurance)
    Note over U,E: On a phone call after the PIN, DTMF 1 → "yes" → engine.confirm → token
```

### Form copilot (v2 Phase 7)
One question at a time, then one form-scoped token over every answer. Details:
[form-copilot.md](form-copilot.md).

```mermaid
flowchart LR
    U[User: app / WhatsApp / phone] --> SES[conversation]
    SES -- planner picked a form skill --> F[kural.forms<br/>copilot + drafts]
    F -- answers, encrypted --> DB[(form_sessions)]
    F -- file, scanned, encrypted, ≤ 24 h --> R[(Redis)]
    F -- "ready": checked answers --> ENG[engine.submit_form]
    ENG -- run + file for this run only --> X[Executor]
    X -- fill, upload from memory, continue --> SITE[official site]
    X -- pending: form values_hash --> G[Guard]
    G -- whole-form read-back --> U
    G -- user + helper tokens, scope form --> X
    X -- submit --> SITE
```

### Community Forge (v2 Phase 8)
See `docs/forge-community.md`. A submission is scanned for personal data and tested in
a separate sandbox worker before review; publishing still goes only through
`kural.skills.publishing`, in the API, after a non-author's review and a maintainer's
passkey step-up.

```mermaid
flowchart LR
  C[Contributor] -- POST /forge/submissions --> API
  API -- PII scan + risk summary --> API
  API -- send_task kural.forge_sandbox<br/>queue forge --> SB["Sandbox worker<br/>own pages from memory · no proxy · no keys<br/>inert token verifier"]
  SB -- report --> DB[(Postgres<br/>forge_*)]
  R[Reviewer ≠ author] -- review + checklist --> API
  M[Maintainer ≠ author] -- passkey step-up + sign approve_hosts --> API
  API -- publishing.approve --> SK[(skills: signed)]
```

### Explore mode and accessibility reports (v2 Phase 9)
See `docs/explore-mode.md` and `docs/a11y-reports.md`. Explore mode has no planner or
LLM: a signed registry, keyword link choice, a read-only browser and the document
reader's grounded template.

```mermaid
flowchart LR
  CE[Conversation engine<br/>no skill matched] -- registry topic words --> OF[offer: shall I look?]
  OF -- yes (deterministic) --> R[(runs _explore<br/>explore_runs)]
  R -- send_task kural.explore_run --> W[Worker]
  W --> RB["Read-only browser<br/>JS off · Kural fetches pages · CSP sandbox<br/>same-origin GETs only"]
  RB -- page text --> DR[document reader<br/>typed facts + check_grounded] --> SP[spoken result + receipt]
  RB -- struggle --> AX[axe-core on script-free HTML] --> AR[(a11y_reports)]
  EX[Executor drift / CAPTCHA] -- rule-level axe only --> AR
  AR --> ADM[Admin: reports, export md/html/pdf]
  R --> ADM2[Admin: explore runs → skill draft → Forge]
```

### Guardian approval (irreversible)
Executor requires `["user","guardian"]` tokens. After the user's yes, the API's guardian
service sends the paired helper a signed, single-use, 5-minute link by Web Push (or
WhatsApp template; the fake outbox in dev/test, `GET /dev/guardian/outbox`). The helper
sees the masked values and taps approve or deny; only approve mints the `guardian`
token. Missing either token → `run.blocked`. See `docs/guardian.md`.

### CAPTCHA handoff
An expected `captcha` step pauses the run and stores only the challenge picture (and the
site's own audio version) encrypted for minutes; the PWA or the helper's link shows it
through 5-minute signed links. A person's answer travels the secret path. An unexpected
challenge, or no answer, ends the run (`handoff.required` / `captcha_unanswered`).
Kural never solves one. See `docs/live-skills.md`.

### Step failure
Post-condition or action failure → repair queue row with a masked accessibility snapshot
(proposal, fresh-context re-check for read skills, human review; never auto-publish —
see `docs/skill-forge.md`). Write step → `run.blocked`. Read step → `step.failed` + a clear spoken
message ("the website has changed…"). Once a write step has been carried out, any later
failure says instead that the request may have been sent and to check the receipt.
