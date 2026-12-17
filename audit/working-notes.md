# Audit working notes (append-only; resume point)

Branch: audit/* off main @ 5936d0f ("Windows quick start", PR #27). Version: v1 + v2 (all 11 v2 phases present).

## Phase 0 - inventory (done)
- Python LOC by module (kural/): api 5348, conversation 2315, db 2003, executor 1992, forge 1681, core 1578,
  contracts 1319, channels 1218, reminders 980, explore 941, voice 920, documents 897, guard 869, forms 787,
  auth 622, planner 530, guardian 481, a11y 433, skills 382, llm 321, dialog 271, consent 210, crypto 189,
  audit 181, repair 155, profile 148, receipts 47. Migrations 0001..0014. 6 signed practice skills + 1 live review draft.
- No stub-only modules found (smallest: receipts 47 LOC, repair 155 LOC - checked in Phase 5).
- Gates (audit/run_make_targets.sh, logs in audit/logs/): ruff, ruff format, import-linter (21 contracts), mypy strict,
  pnpm lint/format/typecheck all exit 0. Frontend unit tests exit 0. Python unit: 736 passed + 1 ERROR which is an
  artefact of MY harness flag `-p no:logging` (caplog fixture unavailable) -> re-run without the flag (see below).
- `make setup/up` need Docker (no daemon in the audit sandbox): UNVERIFIED here; Windows script dry-run only.
- `make` targets that exist: setup keys up down migrate seed compose-smoke sign-skills gen-acl gen-acl-db forge-record
  bench-voice bench-local record-planner eval eval-docs gen-types fmt lint type test test-int e2e check (all documented
  targets exist; my first grep missed `e2e` because of the digit - not a finding).

## Phase 1 - core guarantees (in progress)
Read: guard/tokens.py, guard/minting.py, guard/confirm.py, guard/binding.py, executor/engine.py (_authorise),
conversation/engine.py (confirm, guard_check), planner/*, contracts/skill.py, forge/risk.py, api/deps.py.
Adversarial tests: audit/tests/test_a_core_guarantees.py (52 pass, 2 FAIL = findings A-04, A-05).
Early findings (see REPORT when written):
- A-01 worker/executor container receives JWT_SECRET (+FIELD_ENCRYPTION_KEYS, AUDIT_PEPPER, DB owner creds) -> a
  compromised executor can forge a user JWT and call /runs/{id}/confirm so the Guard mints the token for it.
- A-02 KURAL_ENV defaults to "dev" -> /auth/dev-login (any display_name, admin:true) works if env var is forgotten.
- A-03 admin role read from JWT claim `adm`, not DB per request (CLAUDE.md says DB per request).
- A-04 click/select/etc. may be authored with risk: read (no structural rule).  [audit test fails]
- A-05 forge risk summary does not flag write->read downgrade.  [audit test fails]

## Phase 1 (cont.) / 2 / 3 / 5 / 6 notes (appended after resume)
- Evals (make eval equivalent, `python -m evals`): all 13 suites PASS (exit 0). Sizes: injection 27 pages /
  19 techniques; drift 5 skills x 10 mutators = 50 runs (66.7% survive unaided, 84.4% with repair,
  `modal_overlay` 0%); dialect 212 typed lines, keyword planner, intent 84.4%, WER not measured;
  latency uses fake providers; leak 10 flows, `stack` layer NOT run by default; documents 3 docs + 4 photo
  variants; reminders 1826 IST days, 272 messages; forms 5000 swap cases; forge 6000 PII plants.
- E2E: 8 passed (axe on every screen). Integration 143 passed/1 skipped. Unit 737 passed.
- pnpm audit: 20 advisories, ALL dev tooling (vite/vitest/tinypool/glob/minimatch); `--prod` = 0.
  pip-audit: none. gitleaks full history (73 commits): none. CI audits `--prod` only.
- Integration audit tests (audit/tests/integration): anonymous sweep over 139 routes PASS; cross-user (IDOR)
  sweep over documents/forms/runs/receipts PASS; delete-my-data PASS for seeded tables (users row is
  anonymised, not removed - by design); FAIL: default env=dev (K-03), stale admin claim (K-04), owner can
  DISABLE audit triggers (K-07), expired otp_attempts survive purge (K-12), malformed Content-Length -> 500 (K-17).
- Not verifiable in this sandbox (no Docker daemon): compose up, Squid egress denial from the worker,
  container hardening at runtime, the Windows script, clone-and-run in 15 min, real TalkBack/NVDA.
- Static a11y: `.btn` = min-h-12 (48px); reduced-motion CSS present; SW caches shell only (unit-tested);
  nginx Permissions-Policy `camera=()` vs `<input capture>` -> UNVERIFIED on a real device.
