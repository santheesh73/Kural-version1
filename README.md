# குரல் · Kural v1

Kural lets someone say — in Tamil or English — *"என் கரண்ட் பில் எவ்வளவு?"* ("How much is
my electricity bill?") and hear the answer. It picks a **compiled skill** (a deterministic
Playwright workflow for one task on one official website), runs it in an isolated browser,
and speaks the result. It **never** submits anything without the user's spoken
confirmation, enforced cryptographically — not by trusting an LLM.

Three guarantees:
1. **Never acts without you** — write steps need a single-use token bound to the exact values.
2. **Never stuck alone** — a paired Guardian can approve risky steps (skeleton in v1).
3. **Always verifiable** — every run leaves a receipt and a hash-chained audit trail.

> Status: foundation + skeleton. Only a local **practice site** is automated; STT/TTS/LLM
> run on offline fakes. See the roadmap below.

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

## Architecture in one paragraph
The **API** (FastAPI) hosts the planner (pure, proposes `{skill_id, slots}`) and the
**Guard** (the only holder of the token-signing key). A **Celery worker** runs the
executor: it loads a signed, published skill, opens a fresh Chromium context behind a
**Squid egress proxy** whose allow-list is generated from signed skills, runs semantic-
locator steps, pauses for confirmation tokens / one-time secrets, extracts typed values,
and writes an encrypted receipt and audit events. The **PWA** talks to the API over
REST + WebSocket. See [docs/architecture.md](docs/architecture.md),
[docs/threat-model.md](docs/threat-model.md),
[docs/security-controls.md](docs/security-controls.md) and
[docs/skill-format.md](docs/skill-format.md).

## Roadmap
1. Real STT/TTS adapters (Tamil dialects) and an LLM planner adapter with constrained JSON.
2. Real skills for official sites (one per task), each with token tests.
3. Repair LLM: proposes skill patches into the review queue (never auto-publish).
4. Guardian delivery (WhatsApp / web push) and the guardian approval app.
5. WebAuthn passkeys replacing dev login.
6. Dialect evaluation set, injection-page corpus and DOM drift fuzzer (`evals/`).
