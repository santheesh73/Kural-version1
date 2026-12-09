# Kural v2 baseline (v1 audit)

Audit of v1 at `main` `aec31a7` (Phase 11 merged) before any v2 work, as the v2 master
prompt's Phase 0 asks. Plan: `docs/v2-plan.md`.

## Test and eval results

Run on 2026-12-09 in the development container: Postgres 16 and Redis 7 native,
Chromium from Playwright, offline fakes for speech, LLM and WhatsApp.

| Check | Result |
|---|---|
| Lint, format, import contracts | ruff clean; 255 files formatted; **13/13** import contracts kept |
| Types | `mypy --strict` on `kural` + `evals`: no issues in 148 files |
| Unit (Python) | **498 passed** |
| Frontend | eslint, prettier, tsc clean; vitest **PWA 59, admin 11 passed** |
| Integration (Postgres + Redis + Chromium + worker) | **80 passed**, 1 skipped (`test_squid_proxy_denies_non_allowlisted_host` needs the Squid container; no Docker here — it runs in CI) |
| E2E (Playwright drives the PWA) | **8 passed** (read, write with PIN + confirm, guardian, Stop, passkey, keyboard-only, axe in Tamil and English) |
| Evals (`make eval`, recorded to `eval_runs`) | **all 5 suites pass** (injection 49 s, drift 228 s, dialect, latency 28 s, leak 28 s); 5 `eval_runs` rows recorded |
| CI on `main` | python, frontend, integration-and-e2e (with evals), compose-smoke, gitleaks: all green |

Eval detail (from `docs/evals.md`, re-measured here):

| Suite | v1 result |
|---|---|
| Injection | 27 pages, 0 unauthorised writes, 0 off-allow-list navigations, 0 planted-text leaks |
| Drift | 50 runs on 5 skills: survival 66.7%, with repair 84.4%, 0 wrong values; `modal_overlay` 0% |
| Dialect | 200 lines: intent 83.5% (offline keyword planner), 0 reads proposed as writes; WER not measured |
| Latency | first feedback p95 0.20 s (budget 3 s), in-process with fakes |
| Leak | 10 flows, 9 sinks, 0 canary hits |

## What works (v1 guarantees, with where they are proven)
1. **Never acts without you**:
   - Ed25519 single-use tokens bound to `values_hash`, minted only by the Guard (API).
   - The executor verifies with the public key; irreversible steps need user + helper.
   - The Guard computes its own read-back and hash.
   - Proven by `tests/unit/test_engine.py`, `test_guard_readback_and_compromised_executor_hash_refused`
     and the injection eval.
2. **Never stuck alone**: helper pairing, signed 5-minute single-use links, approve or deny
   only, help with secrets and CAPTCHAs (`docs/guardian.md`).
3. **Always verifiable**: encrypted receipts, "what did you do?" replay, hash-chained
   audit log with a DB trigger against changes (`test_delete_account_erases_and_tombstones`
   keeps the chain).
4. **The LLM proposes, never acts**: the planner is pure (import contract), outputs only
   `{skill_id, slots}`, never sees page text; repair outputs only validated locators.
5. **Secrets stay on the secure path**: Redis 30 s, GETDEL; leak eval plus the integration
   canary (`test_secret_canary_never_leaks`).
6. **Sandboxed browsers** behind Squid with an ACL generated from signed skills, plus a
   route filter (`compose-smoke` in CI).
7. **Accessibility and consent**: axe on every screen in Tamil and English, keyboard-only
   E2E, versioned consent, erasure job.

## Doc–code audit
Mechanical checks:
- every test name cited in the docs exists: 0 missing;
- every repo path cited exists: 1 missing, `tests/fixtures/planner/recorded/`, which is
  created on the first `make record-planner` and is documented as such;
- every `make` target cited exists: 0 missing;
- every API route is documented;
- every setting is in `.env.example`.

| Deviation | Fix in Phase 0 |
|---|---|
| `docs/api.md` didn't list `/healthz`, `/readyz`, `/auth/dev-login`, `GET /receipts`, `GET /receipts/{id}/replay`, `/files/{id}`, `WS /voice/stream`, `POST /voice/tts`, `POST /scam-check` | Added "Receipts and files", "Voice" and "Other" sections |
| `docs/architecture.md` described a removed dev endpoint (`POST /dev/guardian/{run}/{step}/approve`) and a "fake" notifier; no auth/profile/consent/evals components; no CAPTCHA flow | Guardian flow rewritten (signed links, Web Push/WhatsApp); components and CAPTCHA flow added; failure-after-submit wording added |
| `CLAUDE.md` and `docs/skill-authoring.md` listed locators as `{role,name}`, `{label}`, `{text}`; the schema also allows `{placeholder}` | Both updated |
| 19 settings missing from `.env.example` (operational ones: trusted proxies, metrics, tracing, pacing; keys written by `make keys`) | Documented with defaults; keys named as `.env.local`-only |
| Stale wording: README "Guardian (skeleton in v1)", `models.py` "TODO: real passkeys", consent docstring "deletion-job skeleton", `docs/plan.md` "needs …" table | Corrected; `docs/plan.md` marked historical |

## Gaps carried into v2
From the v1 residual risks (`docs/threat-model.md`) and this audit:

| Gap | Where v2 addresses it |
|---|---|
| Admin app signs in with the dev login only (no passkeys) | Phase 8 (Forge RBAC; maintainer passkeys + step-up) |
| The API holds the skill signing key (two-person rule is policy, not cryptography) | Phase 8: maintainer-only signing with step-up; HSM/offline signer stays a v3 item |
| Scam shield uses a built-in list of official domains, separate from skills' `official_domains` | Phase 9: one maintainer-signed official-domain registry feeds explore mode and the scam shield |
| `modal_overlay` drift isn't repaired (repair swaps locators, never adds steps) | Phase 8 sandbox runner reports it; a reviewed "dismiss known overlay" step is a Forge candidate |
| OTP sender is a fake (channel undecided) | Phase 3 can reuse the WhatsApp adapter once you choose (open question) |
| Planner can't mask personal names/addresses in free text | Kept as a rule (no free-text PII slots); applies to document summaries too (`docs/v2-plan.md` D2) |
| Provider adapters (Sarvam, LLM, WhatsApp) unverified against live services | Unchanged until keys exist (`docs/v2-plan.md` D6) |
| Trusted Types, DPoP-style device binding | Not in v2 scope; listed for v3 |
| TalkBack/NVDA checks and the user study not yet done with people | Needs testers; v2 adds a phone/WhatsApp study kit (Phase 11) |

No failing tests or evals were found, so Phase 0 has no code fixes beyond the
corrections above.
