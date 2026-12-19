# குரல் · Kural

Kural lets someone say — in Tamil or English — *"என் கரண்ட் பில் எவ்வளவு?"* ("How much is
my electricity bill?") and hear the answer. It picks a **compiled skill** (a deterministic
Playwright workflow for one task on one official website), runs it in an isolated browser,
and speaks the result. It **never** submits anything without the user's spoken
confirmation, enforced cryptographically — not by trusting an LLM.

Three guarantees:
1. **Never acts without you** — write steps need a single-use token bound to the exact values.
2. **Never stuck alone** — a paired helper (guardian) approves risky steps and can help with
   secrets and website puzzles.
3. **Always verifiable** — every run leaves a receipt and a hash-chained audit trail.

> Status: v1 (phases 0–11) and v2 (WhatsApp, phone calls, documents, reminders, forms,
> community Forge, explore mode, local mode) are built, and the audit findings K-01 to K-23
> that could be fixed in code are fixed (`audit/REPORT.md`). Automated end to end against a local **practice
> site**; live skills (TNPDCL bill status, university result, college attendance) are
> review drafts that need a real target or one real lookup before publishing. Speech,
> LLM and WhatsApp adapters are built but run on offline fakes until keys exist.

## Quick start (local only)

Prerequisites: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 22 + pnpm, Docker
(or native Postgres 16 + Redis 7).

```bash
make setup        # deps + .env from .env.example
make keys         # dev keys + generated Postgres/Redis passwords -> .env.local (gitignored), signs skills, builds proxy ACL
make up           # postgres, redis, api, worker, squid, practice site, pwa, admin
make migrate      # schema + restricted database roles, using the owner login in .env.postgres
make seed         # dev user + encrypted profile + published practice skills
```
On Windows, with only Docker Desktop: see [docs/windows.md](docs/windows.md).

Postgres and Redis have no default password: `make keys` generates them, and Kural refuses
to start without them in every environment. If you upgrade a stack that was created with the
old fixed password, run `docker compose down -v` once (it deletes only development data).

Open the PWA at http://localhost:5173 and type *"my bill"* (dev text fallback), or try
*"submit a meter check request"* to see the PIN entry and confirmation flow.
Admin (Skill Forge) is at http://localhost:5174.

Tests: `make lint type test test-int e2e`, and `make compose-smoke` against the running stack.
Evals: `make eval` (injection pages, drift fuzzer, dialect set, latency, leak scan); see
[docs/evals.md](docs/evals.md).

## Architecture in one paragraph
The **API** (FastAPI) hosts the planner (pure, proposes `{skill_id, slots}`) and the
**Guard** (the only holder of the token-signing key). A **Celery worker** runs the
executor: it loads a signed, published skill, opens a fresh Chromium context behind a
**Squid egress proxy** whose allow-list is generated from signed skills, runs semantic-
locator steps, pauses for confirmation tokens / one-time secrets, extracts typed values,
and writes an encrypted receipt and audit events. The **PWA** talks to the API over
REST + WebSocket. See [docs/architecture.md](docs/architecture.md),
[docs/threat-model.md](docs/threat-model.md),
[docs/security-controls.md](docs/security-controls.md),
[docs/skill-format.md](docs/skill-format.md) and
[docs/skill-authoring.md](docs/skill-authoring.md).

## Docs
| Topic | Page |
|---|---|
| Architecture, API, planner, voice | [architecture](docs/architecture.md), [api](docs/api.md), [planner](docs/planner.md), [voice](docs/voice.md) |
| Security | [threat model](docs/threat-model.md), [security controls](docs/security-controls.md), [privacy and consent](docs/privacy-and-consent.md) |
| Skills | [format](docs/skill-format.md), [authoring](docs/skill-authoring.md), [Forge, review and repair](docs/skill-forge.md), [community Forge](docs/forge-community.md), [live skills](docs/live-skills.md) |
| People | [accessibility](docs/accessibility.md), [guardian](docs/guardian.md), [user-study kit](evals/user_study/README.md) |
| Quality | [evals and latest results](docs/evals.md), [progress](docs/progress.md) |
| v2 | [baseline audit](docs/v2-baseline.md), [plan and decisions](docs/v2-plan.md), [channels](docs/channels.md), [languages](docs/languages.md), [document reader](docs/document-reader.md), [reminders](docs/reminders.md), [form copilot](docs/form-copilot.md), [explore mode](docs/explore-mode.md), [accessibility reports](docs/a11y-reports.md), [local mode](docs/local-mode.md) |

## Before real users
1. One real TNPDCL lookup to finish its result page; real university/college targets.
2. Provider keys (Sarvam, LLM, WhatsApp) with no-retention/no-training terms; then
   `make record-planner` and the dialect recordings for WER.
3. An OTP channel, a published privacy notice and a grievance contact.
4. TalkBack/NVDA checks and the user study.
5. For the v2 channels: Meta approval of the WhatsApp templates (PIN lockout, update
   ready, reminders and the weekly digest), a telephony account (Exotel or Twilio) with recording off and
   DTMF kept out of logs, and native reviewers for Malayalam, Telugu and Kannada.

## v2
v2 takes Kural from an app to a helper anyone can reach, by WhatsApp or a plain phone
call, without weakening any v1 guarantee: the LLM still only proposes, every write
still needs the user's single-use token (and the helper's for irreversible steps), and
secrets still take one secure path, on every channel.

- **One conversation engine for every channel**: the PWA, **WhatsApp** (text, voice
  notes, Yes/No buttons; secrets and writes go to the app or the helper, never chat) and
  **phone calls** (keypad PIN before anything personal, `1` = yes, keyed secrets only
  where the provider keeps them out of recordings). [channels](docs/channels.md)
- **Document reader**: bills, results and letters (PDF or photo) read out from
  grounded, typed fields only; "not sure" when unsure. [document reader](docs/document-reader.md)
- **Reminders** of due dates, only after the user's yes, each with their safe word and
  never a link. [reminders](docs/reminders.md)
- **Form copilot**: long forms one question at a time, a full read-back, one
  form-scoped token. [form copilot](docs/form-copilot.md)
- **Community Skill Forge**: volunteer contributors, PII scan, sealed sandbox runs,
  review by someone else, maintainer signing with a passkey. [community Forge](docs/forge-community.md)
- **Languages**: Malayalam, Telugu and Kannada end to end, blocked in code until two
  native speakers review the confirmation and read-back text. [languages](docs/languages.md)
- **Read-only explore mode** for requests with no skill, on a signed list of official
  sites, plus **accessibility reports** for pages Kural struggles with.
  [explore mode](docs/explore-mode.md), [a11y reports](docs/a11y-reports.md)
- **Local-only mode** (`KURAL_PROFILE=local`): speech, planner and OCR on the machine;
  start-up fails if anything would call a cloud service. [local mode](docs/local-mode.md)
- **Cost controls**: per-user and per-call limits plus global daily caps on STT, TTS and
  LLM calls.

Results: [v1 vs v2 eval table](docs/evals.md#v1-vs-v2). Decisions where the brief
conflicted with a guarantee (D1–D15): [v2 plan](docs/v2-plan.md).

## Roadmap (v3)
1. **Real users first**: the items in *Before real users*, then the v1 and v2 user
   studies (PWA, phone-only, WhatsApp-only testers).
2. **Native review** of the Malayalam, Telugu and Kannada catalogues, then dialect
   recordings and 8 kHz WER for each.
3. **Known-overlay dismiss step**, so the drift fuzzer's `modal_overlay` case is
   repaired instead of handed off.
4. **Guardian-assisted onboarding** (D10) in a form the user owns from the start.
5. **Device binding** (DPoP-style) and **Trusted Types** in the PWA; an offline or HSM
   skill signer.
6. **Local-mode hardware numbers** for Ollama and the AI4Bharat models on CPU and GPU
   tiers (`make bench-local`), and a delivery path for helper approvals that works
   offline.
7. **Hindi**, and more official sites in the explore registry.
