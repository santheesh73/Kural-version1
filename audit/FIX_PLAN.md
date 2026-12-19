# Fix plan

Each item is sized for one Claude Code session. Order within a group is priority order.

## Fix before any real user
1. **Fail-closed environment (K-03).** Default `KURAL_ENV` to `prod`; prod validator (non-default DB/Redis credentials, no dev-login route, public keys present). *Accept:* `test_E3_*` and `test_A02_*` pass; dev still works with `KURAL_ENV=dev`.
2. **Strip API-only secrets from the worker (K-01).** Separate worker settings; DB role with limited grants; startup assertion. *Accept:* `test_A01_*`, `test_A01b_*` pass; worker integration run still green.
3. **Isolate the document parser and harden the API container (K-02).** Namespaced/key-less parse process; `read_only`, `cap_drop`, seccomp for `api`. *Accept:* `test_A07*` pass; documents integration tests green.
4. **Roles from the database per request (K-04).** *Accept:* `test_E4_*` passes; admin/forge tests green.
5. **Structural risk rule + Forge downgrade flag (K-05, K-06).** *Accept:* the two `test_F_*` tests pass; a `click` submit with `risk: read` fails schema validation.
6. **Rate-limit keying behind nginx (K-08)** and **Redis/Postgres auth + loopback bind (K-09).** *Accept:* `test_A09_*`, `test_A08_*`, published-port test pass.
7. **Per-user spend caps (K-10).** *Accept:* a new unit test: one user at the per-minute limit cannot consume more than a fixed share of the daily cap.
8. **[DONE] Audit chain hardening (K-07).** Keyed hash, hashed `detail`, non-owner DB role, published head hash. *Accept:* `test_A14_*`, `test_E7_*` pass.
9. **[DONE] Retention sweep and erasure coverage (K-12, K-13).** *Accept:* `test_E8_*` passes; an erasure test enumerates every user-linked table against a keep-list.

## Fix before showing recruiters
1. **[DONE]** Correct the false claims in CLAUDE.md, docs/api.md and `_child.py`, and the README title (K-19), with a lint that keeps them true.
2. **[DONE]** CSP/HSTS headers in nginx (K-11) and a minimal public `/readyz` with the detail behind admin (K-16).
3. **[DONE]** Run the leak scan stack layer in CI and rename the `wrong_values` metric (K-20).
4. **[DONE]** Bump vite/vitest and add a full `pnpm audit` CI job (K-18).
5. Add a "How it was tested / what is not tested" table to the README with the numbers from `evals/results/latest.json`.
6. Record a 2-minute demo (Tamil bill read; confirmed write with PIN; helper approval).

## Fix before v2/v3 features
1. **[DONE, with a human step left]** Single source of truth for official domains and a human-verified evidence record for each live skill (K-15).
2. **[DONE, per account by design]** Phone PIN: 6 digits, back-off locks, helper told once a day (K-14). A per-source lock is not possible: the caller number is the only source and it is what a spoofer copies.
3. **[DONE]** `Content-Length` handling and streaming size limit (K-17).
4. Real-device accessibility pass (TalkBack/NVDA) and fix what it finds.
5. Real dialect audio and 8 kHz WER; real-provider latency numbers.
6. Native review of Malayalam/Telugu/Kannada confirmation text before enabling any of them.
7. **[DONE, checked statically]** Worker/API network split, parser refused by `DENY_PEER_CIDRS`, beat limits asserted (K-22, K-23). Run `scripts/compose_smoke.sh` on a real Docker stack to prove it.
