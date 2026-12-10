# குரல் · Kural v1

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

> Status: v1 complete (phases 0–11). Automated end to end against a local **practice
> site**; live skills (TNPDCL bill status, university result, college attendance) are
> review drafts that need a real target or one real lookup before publishing. Speech,
> LLM and WhatsApp adapters are built but run on offline fakes until keys exist.

## Quick start (local only)

Prerequisites: Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 22 + pnpm, Docker
(or native Postgres 16 + Redis 7).

```bash
make setup        # deps + .env from .env.example
make keys         # dev keys -> .env.local (gitignored), signs skills, builds proxy ACL
make up           # postgres, redis, api, worker, squid, practice site, pwa, admin
make migrate
make seed         # dev user + encrypted profile + published practice skills
```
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
| v2 | [baseline audit](docs/v2-baseline.md), [plan and decisions](docs/v2-plan.md), [channels](docs/channels.md), [languages](docs/languages.md), [document reader](docs/document-reader.md), [explore mode](docs/explore-mode.md), [accessibility reports](docs/a11y-reports.md) |

## Before real users
1. One real TNPDCL lookup to finish its result page; real university/college targets.
2. Provider keys (Sarvam, LLM, WhatsApp) with no-retention/no-training terms; then
   `make record-planner` and the dialect recordings for WER.
3. An OTP channel, a published privacy notice and a grievance contact.
4. TalkBack/NVDA checks and the user study.

## v2 (in progress)
v2 adds WhatsApp and phone-call channels, a document reader, reminders, a form
copilot, a community Skill Forge, Malayalam/Telugu/Kannada, local-only mode, accessibility
reports and a read-only explore mode. Baseline: [docs/v2-baseline.md](docs/v2-baseline.md);
plan and open decisions: [docs/v2-plan.md](docs/v2-plan.md). Built so far: one
conversation engine for every channel, WhatsApp (text, voice notes, buttons) and phone
calls with a keypad PIN ([docs/channels.md](docs/channels.md)); the language foundation,
with Malayalam, Telugu and Kannada blocked until native review
([docs/languages.md](docs/languages.md)); and the document reader, which reads out
bills, results and letters from grounded fields only
([docs/document-reader.md](docs/document-reader.md)); and reminders of due dates, only
after the user says yes, each starting with their own safe word and never carrying a
link ([docs/reminders.md](docs/reminders.md)); and a form copilot that fills long
forms one question at a time, then reads the whole form back and sends it only with one
form-scoped token (and the helper's approval)
([docs/form-copilot.md](docs/form-copilot.md)); and a community Skill Forge where
volunteers submit skills that are scanned for personal data, tested in a sealed sandbox,
reviewed by someone else and signed by a maintainer with a passkey, plus native-speaker
translation review ([docs/forge-community.md](docs/forge-community.md)); and a
read-only explore mode that, with the user's yes, reads dates and amounts from a signed
list of official sites without ever filling or sending anything
([docs/explore-mode.md](docs/explore-mode.md)), with accessibility reports for pages
Kural struggles with ([docs/a11y-reports.md](docs/a11y-reports.md)); and a local-only
mode (`KURAL_PROFILE=local`) where speech, the planner and OCR run on the machine and
start-up fails if anything would call a cloud service
([docs/local-mode.md](docs/local-mode.md)).

## Roadmap ideas from v1
1. **WhatsApp voice channel**: send a voice note, get the answer back, with the same
   planner, Guard and tokens.
2. **IVR / phone call**: for people without a smartphone.
3. **Document reader**: read out a bill, letter or form photo (typed parsers, no free
   text to the planner).
4. **Reminders**: due dates from receipts, spoken in time.
5. **Form copilot**: guided filling of long government forms, one question at a time.
6. **Community Skill Forge**: volunteers record skills; same two-person review and
   server-side signing.
7. **More languages**: Telugu, Kannada, Malayalam, Hindi.

Smaller follow-ups: a known-overlay dismiss step (the drift fuzzer's `modal_overlay`
gap), DPoP-style device binding, Trusted Types, admin passkey sign-in (done in v2 Phase 8), and an
offline/HSM skill signer.
