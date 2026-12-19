# CLAUDE.md — Kural v1

Kural is a Tamil/English voice agent that runs **compiled, signed website workflows
("skills")** for visually impaired and elderly users, then speaks the result.

## The one rule
**The LLM proposes; it never acts.** The planner outputs only `{skill_id, slots}`
(`kural/contracts/planner.py`). The executor only runs **published, signature-verified**
skills. Every `write`/`irreversible` step needs a single-use Ed25519 token minted by the
Guard, bound to the exact values typed (`values_hash`). Irreversible steps need a user
**and** a guardian token. These are enforced in code, never by prompt.

## Module boundaries (enforced by `import-linter`, see `pyproject.toml`)
- `kural.planner` must not import executor/db/crypto/guard/api/audit/receipts or any
  network/browser/DB library. It is a pure function of (utterance, catalog).
- `kural.executor` must not import `kural.planner`; it holds only the Guard **public** key.
- Only `kural.guard.minting` mints tokens; only the API (Guard) process imports it and
  only it gets `GUARD_SIGNING_KEYS`. The worker container gets an empty value.
  Every executor process (worker, Forge sandbox, maintenance) also holds no `JWT_SECRET`
  or provider key, runs on its own least-privilege DB role (`kural/db/roles.py`) and
  refuses to start if it has an API secret (`kural/core/safety.py`, K-01).
- `kural.contracts` is the source of truth; TS types are generated (`make gen-types`).

## Layout
`kural/{core,contracts,db,api,auth,voice,planner,guard,crypto,audit,skills,executor,
repair,forge,guardian,receipts,conversation,channels,documents,reminders,forms,explore,a11y}`, `skills/` (YAML; `.sig` generated per-developer, gitignored; `skills/live/` = review-only
live skills, templates, fixtures),
`practice_site/` (fake bill site with a hidden prompt-injection string), `apps/pwa`,
`apps/admin`, `e2e/`, `evals/` (injection pages, drift fuzzer, dialect set, latency, leak
scan, user-study kit; `make eval`), `infra/`, `scripts/`, `docs/`.

## Run / test (local only)
```
make setup && make keys && make migrate && make seed     # needs postgres + redis
make up            # full docker compose stack
make lint type test
make test-int      # postgres+redis+chromium; starts worker+practice site itself
make e2e           # Playwright drives the PWA end to end
make eval          # eval suites -> eval_runs + evals/results/ (docs/evals.md)
```
Without Docker: run Postgres 16 + Redis 7 natively, set `CHROMIUM_PATH` if needed and
`BROWSER_HOST_RULES="MAP practice.kural.local 127.0.0.1"`.

## Conventions
- Python 3.12, `mypy --strict`, ruff; no `Any` in services without a comment saying why.
- Small typed functions; comment the **why** of every security decision.
- Money is a string (`"1234.50"`), never float. Timestamps UTC. IDs UUIDv7.
- All user-facing strings are bilingual `{ta, en}`; Tamil first.

## Security do / don't
- **Never** log, emit, store or send to the planner/LLM a secret or full PII. Use
  `last4`/`masked_value`. Redaction (`kural/core/redaction.py`) is a backstop, not a licence.
- **Never** trust a step's `risk` label: `kural/contracts/skill.py` rejects a read click or tick named like a pay/delete/confirm/apply action, and a submit-named read click needs `lookup: true` (shown in Forge review).
- **Never** add CSS/XPath locators. Locators are `{role,name}`, `{label}`, `{placeholder}` or `{text}`.
- **Never** let page text reach the planner; extracted text only goes through typed parsers.
- Documents (`kural/documents`) are untrusted data: never to the planner or any model,
  never start a run, reminder or message. Speak only labelled, typed fields by template;
  every spoken number must pass `check_grounded`; low confidence is "not sure", a
  repeated label with another value is a conflict. Parse only in the limited child
  (`_child.py`, kernel-confined: `kural/core/sandbox.py`) and, in production, only in the
  isolated parser container (`parser_app.py`: no secrets, no database, no internet; K-02);
  never store the file; ids leave the server as last 4.
- **Never** let the planner import side-effectful modules; never "fix up" invalid proposals.
- **Every new write/irreversible step needs token tests** (no token, wrong values, replay,
  and guardian where irreversible) — copy the patterns in `tests/unit/test_engine.py`.
- New hosts in a skill must be in the generated proxy ACL (`make gen-acl`) or it won't load.
- Confirmation is the deterministic matcher in `kural/guard/confirm.py` — never an LLM.
- Secrets: client → `POST /runs/{id}/steps/{step}/secret` (or, on a phone call at PIN
  assurance, DTMF digits) → `kural.conversation.engine.store_secret` → Redis (30 s TTL) →
  executor GETDEL → typed. No other path. Never take a secret from chat text or speech.
- Languages: Malayalam/Telugu/Kannada text lives in `kural/core/translations/*.json` with a
  review status. Never use, or mark reviewed, a translation outside the Forge review
  (`kural/forge/translations.py` → `scripts/apply_translation_reviews.py`; approvals are
  bound to the text's hash, 2 native reviewers for critical text); never
  let a draft yes-word confirm or a draft string reach a user (`kural/core/languages.py`).
- Channels (`kural/channels`) only translate I/O; decisions live in `kural/conversation`.
  Buttons/DTMF are inputs to the deterministic matcher, never a shortcut to a token. A
  channel that only knows the number (`assurance="channel"`) never confirms a write.
  Never send signed (bearer) links over WhatsApp/phone; the only links a channel sends
  are app links (`kural/conversation/app_link.py`: fragment id, owner's sign-in, single
  use). Webhooks are verified (HMAC) before parsing; media is size-capped, sniffed and
  decoded only in the limited ffmpeg child (`kural/channels/whatsapp/media.py`), never
  stored. Log channel metadata only; store numbers only as `ref_hash` + last 4 (one
  exception, D11: the WhatsApp number a user consented to get reminders on, encrypted in
  `reminder_settings`, used only while it is still that user's active link).
- Forms (`kural/forms`) only gather answers: one field at a time, each checked by the
  signed skill's rules; commands only as whole utterances. A form's submit step is its
  only write and needs one `scope: form` token over every field (and the helper when the
  form says so); never mint per field. Files are a `sha256:` ref; the bytes stay
  encrypted in Redis and reach the browser only from memory, hash-checked. Drafts are
  encrypted, private and expire.
- Reminders (`kural/reminders`) only remind: created only after the user's yes (one per
  reminder, deterministic matcher); the due date is read on the server from the receipt
  (`reminder_hints`) or a sure, unconflicted document fact, never taken from a client.
  Never run, plan, mint or browse from them (import contract). Every message starts with
  the user's safe word, carries the warning, and has **no link** and no number but the
  due date; skill titles go through `text.safe_what`. Never send in quiet hours or after
  the due day. The safe word is HMAC + encrypted, never logged or returned.
- Phone calls: the caller number comes only from a signature-checked answer webhook, and
  the media socket only opens with its single-use stream token. Nothing personal runs
  before the Argon2id phone PIN. Link codes, PINs and secrets are keyed, never spoken: no
  STT in those stages. Phone secrets stay off unless the provider keeps DTMF out of
  recordings (D4). Never ask a provider to record a call. Every call path must respect
  the cost limits in `kural/conversation/call.py`.
- Skills changed in the admin app are signed only by `kural.skills.publishing` (API),
  after review by a *different* admin; never sign from the worker, repair or the
  sandbox. Community submissions (`kural/forge/community.py`) reach it only through
  `sign`: an approving review by a non-author, a clean PII scan, a passing sandbox run,
  a maintainer who is not the author, a passkey step-up, and every added host named.
  Roles come from the database per request, never from the client or a token.
- The Forge sandbox (`kural/forge/sandbox.py`, `forge` queue) runs unsigned drafts only
  on their own fixture pages, served from memory: no proxy, no other host, no keys, and
  a verifier whose private key was discarded, so a write can never happen. Keep it
  importing no publishing, minting, planner or API code (import contract).
- Explore mode (`kural/explore`) only opens and reads registry sites: no LLM, no
  locator actions, no tokens (import contract "Explore only reads"). The registry is
  signed (`sign_registry`, never a skill signature); pages are fetched by Kural (no
  off-site redirects, CSP `sandbox`), JS off, same-origin GETs only; links that act are
  never followed; only typed, grounded facts are spoken. A run becomes a skill only
  through the Forge.
- Local-only mode (`KURAL_PROFILE=local`, `kural/core/profile.py`): any HTTP client for a
  provider or notification is made by `egress_client` (never a bare `httpx.AsyncClient`),
  and every new cloud provider must be listed in `active_providers` so the start-up
  self-check refuses it. Only target-site traffic through the egress proxy is exempt.
- Paid model calls (STT, TTS, LLM) are built by the factories with the global daily cap
  (`kural/core/spend.py`); a new provider goes through them, never around them.
- Accessibility reports (`kural/a11y`) hold no personal data: from the executor only
  rule-level axe results and a scrubbed path; selectors and the masked tree only from
  explore's public pages. Kural never sends a report anywhere.
- Forge fixtures and test values must pass `kural/forge/pii.py`; findings are shown as
  last 4 only. Reports take a fixed reason, never free text.
- Repair/Forge input (drift snapshots, recordings) is untrusted page data: masked at
  capture, never sent to the planner, and only ever turned into a validated `Locator`.
- Live skills (`skills/live/`) are review drafts: never sign them from disk or add them
  to `skills/practice/`; verify the official domain and terms first (`docs/live-skills.md`).
- Every `text` extract needs a tight `pattern`: extracted text is spoken, so treat it as
  attacker-controlled. Prefer currency/date/number.
- Evals never weaken a control to pass: tokens only from the harness's ephemeral keys
  when a case says the user said yes; secrets only via the secret channel. Product code
  must not import `evals`/`tests`/`scripts`. New injection techniques → a new case page.
- Dialect recordings and user-study sheets are personal data: never in git.
- **Never** solve or bypass a CAPTCHA. Expected ones are `captcha` steps answered by a
  human through the secret channel; anything else is a handoff.
- Fixtures from real sites go through `scripts/sanitise_fixture.py` + human review; no
  real personal data in the repo, ever.
- No deployment scripts, cloud config or hosting instructions in this repo.
