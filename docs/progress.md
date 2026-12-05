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
