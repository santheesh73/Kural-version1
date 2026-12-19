# Kural audit report

Audited commit: `main` @ `5936d0f` (v1 + v2 phases 0-11 + Windows quick start), 2026-12-17. Auditor-written files are only under `audit/`; no application code was changed. Run every adversarial test with `audit/run_audit_tests.sh` (failures are expected: each is a finding).

## Re-audit (after the Batch 1-3 fixes)

Re-checked on the fix branch (13 commits on top of the audit commit `c94881f`, one finding per commit). Same method: the adversarial tests in `audit/tests/`, the product's own suites, and now a real Docker run (`audit/DOCKER_VERIFICATION.md`).

### Fixed (9 findings: 3 High, 6 Medium)

| ID | Was | Now | Proof |
|---|---|---|---|
| K-03 (High) | `KURAL_ENV` defaulted to `dev`; `/auth/dev-login` open | defaults to `prod`; start-up refuses dev-login, dev flags, default/dev keys, non-https origins, localhost passkey ID, debug docs, empty parser URL | `tests/unit/test_safety.py`; audit E3 green |
| K-01 (High) | worker held JWT secret, audit pepper, API keys, owner DB role | worker, Forge sandbox and maintenance start with none of them (they refuse to start with one) and run on their own least-privilege DB roles | audit A01/A01b green; `tests/integration/test_compromised_worker.py`; Docker run: worker role denied on `users`/`audit_log`/`DROP` |
| K-02 (High) | parsing child could read the API's environment (Guard keys) | parsing runs in its own `doc-parser` container with no secrets, DB, Redis or internet, and the child is confined by Landlock + seccomp | audit A07/A07b green; Docker run: parser env holds no secret, no route to Postgres/Redis/internet; API now read-only, non-root, caps dropped |
| K-04 (Medium) | admin/Forge role came from the JWT | tokens carry identity only; roles are read from the database on every request | audit E4 green; `tests/integration/test_roles_from_database.py` |
| K-05 (Medium) | a write step could be authored as `risk: read` | the schema classifies by action and target words (English + Tamil); a read click named like a commit is refused, a submit-named read click needs `lookup: true` | `tests/unit/test_risk_by_target.py` (17); audit F click test green |
| K-06 (Medium) | Forge review did not show a write->read downgrade | review returns and the admin UI shows every risk, secret, allow-list and helper change in a red alert box | audit F risk-summary test green; admin UI test |
| K-08 (Medium) | one rate-limit bucket for every user behind nginx | nginx overwrites `X-Forwarded-For`; the API trusts only the two nginx addresses | audit A09 green; `tests/unit/test_proxy_deployment.py` (**UNVERIFIED live**: the nginx images were not built in the Docker run) |
| K-09 (Medium) | Redis without a password, Postgres `kural:kural`, API on all interfaces | generated passwords, refusal to start on a weak or missing one in every environment, API on loopback only | audit A08 + published-port test green; `tests/unit/test_credentials.py` (26) |
| K-10 (Medium) | one account could use the whole daily STT/TTS/LLM budget | per-user daily caps next to the global ones, charged before the global counter, on every channel | `tests/unit/test_spend_per_user.py` (includes a test that fails if any STT/TTS call is outside the per-user wrapper); `tests/integration/test_voice.py::test_a_tts_call_is_counted_against_the_signed_in_user` |

### Audit tests: 19 failing before, 6 now (of 103)

Still red, by design, because they belong to findings not in this batch: `A10` (K-11, CSP header), `A14` and `E7` (K-07, audit chain), `A17` (K-15, official-domain list), `E8` (K-12, retention sweep), `E9` (K-17, Content-Length).

**Two audit tests were amended, and you should know exactly how** (the rule was "do not weaken a test"; these are the two places a fix made the old test's *method* invalid while its *claim* is unchanged):
1. `test_F_forge_risk_summary_flags_downgrade_write_to_read` built its attack by relabelling a write click as `risk: read`. K-05 now rejects that at the schema, so the test could not even build the draft. It now also sets `lookup: true` on click steps (the one thing an attacker has left), and the assertion that the review must flag the downgrade is **unchanged**.
2. `test_A07b` read the parent's `/proc/<pid>/environ` and asserted the output was `"False"`. With Landlock the read is now refused, so the child prints `"denied"`. The assertion accepts `"False"` or `"denied"`; `"True"` (the canary was readable) still fails it. It fails without the fix.
Also `audit/route_map.py` skips the new start-up safety check, since it only lists routes.

### Real problems this round found in my own work
- **API could not reach Postgres or Redis in compose** (K-02 follow-up, `7e30456`): a shallow YAML merge dropped the shared `environment`. Only a real `docker compose up` shows it; now a unit test guards it.
- **The test-suite rate-limit reset never worked** (it scanned `ip:*`; the limiter writes `kural:rl:ip:*`), so a full run could 429 a `dev-login`. And two WhatsApp reminder tests counted messages before the previous reply's voice note had gone out. Both are test fixes only (`b2ca840`).
- **K-23 (new, Low, not fixed):** the worker and the doc-parser share a network with the API's port 8000, so they can reach it. They hold no token and every protected route answered 401, but the worker has no need to reach the API at all. For the Medium/Low batch.

### Results (final gate)
| Check | Result |
|---|---|
| Unit | 941 passed |
| Integration (real Postgres, Redis, worker, Chromium) | 167 passed, 1 skipped (needs Docker) |
| End to end (Playwright) | 8 passed |
| Evals | 13 of 13 pass (injection 27 pages 0 unauthorised, leak 0 hits, languages 0 false yes, telephony 0 false yes) |
| Frontend | admin 25, PWA 92 passed |
| ruff, ruff format, mypy strict, import-linter (21 contracts), gitleaks | clean |
| Docker (real daemon, repo compose) | pass on the nine requirements in `audit/DOCKER_VERIFICATION.md`; **not run:** the repo's own Dockerfile (blocked hosts), a real browser job inside the worker, ffmpeg/Tesseract, the nginx images |

Behaviour changes to know about: the published API port is loopback-only; an existing Postgres volume keeps its old password, so run `docker compose down -v` once; `KURAL_ENV` unset now means production, so a dev stack must say `KURAL_ENV=dev`.

### New scorecard
| Area | Before | Now | Why |
|---|---|---|---|
| Core guarantees | 7 | 8 | the three indirect routes around the token guarantee (K-01, K-02, K-05/06) are closed and tested; the audit chain can still be rewritten by the app's own DB role (K-07) |
| Security | 5 | 7 | safe default, no shared secrets in the executor, isolated parser, hardened API, real client IP, credentials everywhere; still no CSP header (K-11) and no live-nginx check |
| Privacy | 7 | 7 | unchanged: retention sweep gaps (K-12) and Forge erasure (K-13) remain |
| Accessibility | 7 | 7 | unchanged: no real TalkBack/NVDA test |
| Reliability | 7 | 7 | unchanged; two flaky tests fixed, drift survival the same (66.7% / 84.4%) |
| Evals honesty | 8 | 8 | unchanged |
| Code quality | 8 | 8 | unchanged |
| Docs accuracy | 7 | 7 | new controls documented (rows 162-166); K-19 items remain |
| Portfolio readiness | 8 | 8 | unchanged; the Docker run now backs the hardening claims |

Verdict: still **ready for demo only**, but the three High findings are closed, so the remaining blockers are the Medium/Low list and the provider keys, reviews and user testing already listed.

## Re-audit 2 (K-07, K-12, K-13)

Three more findings fixed, one commit each, on the same branch (`17c52fe` K-07, `7e7b788` K-12 + K-13).

| ID | Was | Now | Proof |
|---|---|---|---|
| K-07 (Medium) | the chain hash was an unkeyed SHA-256; `detail` was outside it; the app's own DB role (the table owner) could switch the append-only triggers off; nothing outside the database recorded the head | the hash is an HMAC under a key derived from `AUDIT_PEPPER` and covers a digest of `detail`; an unkeyed row past the old prefix is refused; the maintenance process publishes the head every 10 minutes to a log line and an append-only file the API mounts read-only, and verification requires every published head to still be present; the API connects as the non-owner `kural_api` (no DDL, `audit_log` SELECT + INSERT only); the owner's password is only in `.env.postgres` and a one-shot `migrate` container, and the API refuses to start with it | audit A14 and E7 green; `tests/integration/test_audit_tamper.py` (API role refused DISABLE TRIGGER/UPDATE/DELETE/TRUNCATE/DROP; an owner edit with the trigger off is caught; a cut tail is caught by the published head); `tests/unit/test_audit.py`, `test_safety.py`, `test_compose_env.py` |
| K-12 (Low) | the sweep skipped `otp_attempts`, `sessions`, `guardian_requests` | all three swept (an OTP attempt is kept while it still locks a contact out; a guardian request a week past expiry); the maintenance role gets only the grants this needs | audit E8 green; `tests/integration/test_retention_erasure.py`; `tests/unit/test_retention_coverage.py` fails when a table gets an expiry column nobody decided about |
| K-13 (Low) | `forge_recordings` were not erased with the account (UNVERIFIED in the audit; confirmed by reading the model: an author-keyed row survived) | erased; every column pointing at a user is now listed as erased or kept-with-a-reason, and a unit test compares that list with the models | `tests/unit/test_erasure_coverage.py`, `test_retention_erasure.py::test_erasing_a_contributor_removes_their_recordings` |

### Audit tests: 3 failing now (of 103)
`A10` (K-11, CSP header), `A17` (K-15, official-domain list), `E9` (K-17, Content-Length), all outside this batch.

**Audit tests amended in this round, as before with the claim unchanged:**
1. `test_A14` called `verify_chain(events)`; the function now needs the key, so it passes `a.key`. It now asserts three things: truncation verifies without an anchor (the honest limit of any chain), the same truncation IS caught with a published head, and rebuilding the chain without the key raises `AuditChainError` (stricter than the old bare `Exception`).
2. `test_audit_detail_column_is_outside_the_hash` documented a weakness. It is replaced by `test_audit_detail_column_is_inside_the_hash`, which checks by reading the code that `detail_digest` is part of `build_event` and is recomputed from the stored `detail` on read.
3. The other `verify_chain(...)` calls in that file only gained the key argument.

### Things this round found in my own work
- A full integration run failed 7 tests on the first try: the canary tests dump the whole database with `pg_dump` as the API's role, which cannot read sequences. The dump is an operator action, so the tests now do it as the schema owner. No product code changed for this.
- `scripts/gen_ts_client.py` put the generated owner password into the environment of the API it builds, and the new start-up refusal caught it; it now leaves it out.
- The compose `migrate` service is the only one besides Postgres that reads `.env.postgres`; a test pins that.

### Not verified
- The compose changes (the `migrate` service, the read-only anchors volume, the `kural_api` URL) were checked by unit tests and by running the same steps natively, **not by a real `docker compose up`** in this round. `scripts/compose_smoke.sh` has the new assertions and runs in CI.
- Nothing publishes heads yet in a native dev setup unless `AUDIT_ANCHOR_PATH` is set; without it `/admin/audit/verify` checks the chain only.
- Rotating `AUDIT_PEPPER` now also changes the chain key, so old rows stop verifying; it is documented in `.env.example`, and there is no key-rotation path for the chain yet.

### Results (final gate on `7e7b788`)
| Check | Result |
|---|---|
| Unit | 971 passed |
| Integration | 173 passed, 1 skipped (needs Docker) |
| End to end | 8 passed |
| Evals | 13 of 13 pass |
| Frontend | admin 25, PWA 92 passed |
| ruff, ruff format, mypy strict, import-linter (21 contracts), gitleaks | clean |

### Scorecard now
| Area | Before | Now | Why |
|---|---|---|---|
| Core guarantees | 8 | 8 | unchanged |
| Security | 7 | 8 | the audit log can no longer be rewritten by the app's own role, nor by someone who only has the database; the API no longer holds the owner login |
| Privacy | 7 | 8 | retention and erasure cover every expiry and user-linked table, and a test keeps it so |
| Others | unchanged | | |

Verdict unchanged: **ready for demo only**. Open: K-11, K-14, K-15, K-16, K-17, K-18, K-19, K-22, K-23.

## Re-audit 3 (K-11, K-15, K-17)

Three more findings fixed, one commit each: `5995f18` K-17, `f0584c5` K-11, `c055ccc` K-15. **All 103 audit tests now pass** (93 static, 10 integration); they were red on 19 at the start of the fixing.

| ID | Was | Now | Proof |
|---|---|---|---|
| K-17 (Low) | a non-numeric `Content-Length` was a 500; the whole body was read into memory before its size was checked | pure-ASGI guard: a malformed, negative or conflicting length is a 400, a declared length over the cap is a 413 before any read, a chunked body with no length is counted as it arrives and cut off at the cap; refusals carry the security headers | audit E9 green; `tests/unit/test_request_guard.py` (15). I ran the new tests against the old middleware: 9 of them fail, including an endless chunked body it would never have stopped reading |
| K-11 (Low) | nginx sent no CSP or HSTS; the CSP was a `<meta>` tag, which cannot set `frame-ancestors` | nginx sends CSP (`default-src 'self'`, `script-src 'self'`, no inline or eval, `object-src`/`base-uri` none, `frame-ancestors 'none'`) and HSTS | audit A10 green; four new tests in `test_proxy_deployment.py`, including that the header is not narrower than the PWA's own policy and that the static location has no `add_header` (nginx would drop the server-level ones) |
| K-15 (Low, UNVERIFIED) | the scam shield's own list disagreed with the live skill: the real TNPDCL domains were "lookalikes", two domains with no evidence were "official" | `kural/guard/official_domains.yaml` is the one list, each entry saying how far it was checked; a test requires every skill's domains and every explore site to be in it | audit A17 green; `tests/unit/test_official_registry.py` (15) |

### What K-15 does not settle
This environment cannot check a domain against the organisation's own pages, so:
- `tnebltd.gov.in` and `tnpdcl.org` are `verified` on the evidence already in `docs/live-skills.md` (2026-12-06); `tnebnet.org` is `linked` (the official bill-status page links to it), not checked on its own.
- `tnreginet.gov.in`, `uidai.gov.in`, `incometax.gov.in`, `onlinesbi.sbi` are `listed`: well known, **not re-checked by this project**.
- `tnpdcl.gov.in` and `tangedco.gov.in` have no evidence in the repository, so they are `unconfirmed`: a visit to that exact domain is no longer called official, and lookalikes of them are still flagged. If either is real, someone needs to confirm it and change the status with the evidence.
- The proxy ACL is still generated from the skills' `domain_allowlist`, not from this list; the consistency test is what ties them together.

### Not verified
- nginx was not run: the Docker Hub image pull was rate-limited (429), so the new headers are checked by reading `nginx.conf`, not by a request to a running container. `scripts/compose_smoke.sh` does not yet assert the CSP header from a live response.
- HSTS is inert over plain HTTP; it takes effect once whatever terminates TLS in front serves the app over https.

### Results (final gate on `c055ccc`)
| Check | Result |
|---|---|
| Unit | 1005 passed |
| Integration | 173 passed, 1 skipped (needs Docker) |
| End to end | 8 passed |
| Evals | 13 of 13 pass |
| Frontend | admin 25, PWA 92 passed |
| Audit tests | 103 of 103 pass |
| ruff, ruff format, mypy strict, import-linter (21 contracts), gitleaks (staged and full history) | clean |

### Scorecard now
| Area | Before | Now | Why |
|---|---|---|---|
| Security | 8 | 8 | CSP/HSTS header and a guard that cannot be crashed or made to buffer; still no live-nginx check and no real-device test |
| Docs accuracy | 7 | 7 | rows 167-171 added; the K-19 items are still open |
| Others | unchanged | | |

Verdict unchanged: **ready for demo only**. Open: K-14, K-16, K-18, K-19, K-22, K-23.

## Re-audit 5 (K-19, K-20, K-22, K-23)

The last four fixable findings are fixed: `c8e23d2` K-19, `66be765` K-20, `91826b1` K-22 and K-23. **All 103 audit tests pass** (93 static, 10 integration). K-21 is not a code finding: it lists what this sandbox could not check, and stays open.

| ID | Was | Now | Proof |
|---|---|---|---|
| K-19 (Low) | the README was titled for another project; the docs said the parser child was sandboxed by a module that did not do it, and that health was rate-limit exempt; "the executor has no minting path" was a grep for two words | each claim fixed; the minting test asks the import graph (`chain_exists`, as packages) and the syntax tree; a new lint fails when a controls row cites a test or file that does not exist | `tests/unit/test_docs_claims.py`; `test_executor_has_no_minting_code_path` (mutation check: it fails when the executor imports minting) |
| K-20 (Info) | the leak scan's stack layer (database dump, Redis, service logs) ran only by hand; a documents metric named `wrong_values` counted fields, not values | CI runs `python -m evals --record --stack`; the metric is `wrong_fields`, with the number that matters (`confident_wrong_values`, bar 0) kept apart | `test_documents_metric_names_say_what_they_count`; `python -m evals documents leak --stack` passes |
| K-22 (Info) | the audit test excused the beat service from the hardening checks | the compose file already gave beat the same limits; the excuse is removed, so deleting them now fails | `audit/tests/test_b_infra_static.py::test_exposed_workers_are_hardened[beat]` |
| K-23 (Low) | the worker, sandbox, parser and API all sat on one network, so a compromised worker could open the API's port | compose has two inner networks: postgres and redis on both, the API only on `api-data`, every worker-side service only on `backend`. The parser must share a network with the API (the API calls it), so there a second lock applies: `DENY_PEER_CIDRS` makes the API answer 403 (websocket: close 1008) to any TCP peer in the parser's subnet, by the socket address and never by a header | `tests/unit/test_compose_networks.py` (5 tests; mutation check: a worker joining `api-data` fails), `tests/unit/test_request_guard.py` (5 new), `scripts/compose_smoke.sh` |

### What these do not settle
- **K-23 is verified by reading the compose file and by unit tests of the middleware, not on a running Docker network.** There is no usable Docker here. `scripts/compose_smoke.sh` now has the live check (the worker cannot connect to the API; the parser gets 403); it has not been run.
- **The parser can still open a connection to the API's port.** It shares a network with it. The refusal is the API's, and it holds only while `DENY_PEER_CIDRS` matches the parser's subnet; a test fails if the compose text for the two differ.
- **K-22 was already true in compose.** Only the test changed. I do not know why the original audit read it as missing.
- **K-20 is partly not a code fix.** The datasets are still small and use fake providers; real dialect audio, 8 kHz error rates and real-provider latency need real recordings and keys.
- **K-21 stays open:** nginx headers and `/metrics` against the real image, a real browser against the production build, TalkBack and NVDA, real WhatsApp and telephony providers, and the three new languages awaiting native review.

### Results (final gate on `91826b1`)
| Check | Result |
|---|---|
| Unit | 1035 passed |
| Integration | 182 passed, 1 skipped (needs Docker) |
| End to end | 8 passed |
| Evals | 13 of 13 pass |
| Frontend | admin 25, PWA 92 passed |
| Audit tests | 103 of 103 pass |
| ruff, ruff format, mypy strict, import-linter (21 contracts), gitleaks | clean |

### Tests I changed
- `audit/tests/test_b_infra_static.py`: **strengthened**, not relaxed. The beat exemption is gone.
- `tests/unit/test_import_contracts.py::test_executor_has_no_minting_code_path`: rewritten from a text search to an import-graph and syntax-tree check, which is stricter (the old one passed if the import was written differently).
- The documents suite renames `wrong_values` to `wrong_fields` in `evals/documents/suite.py`, `evals/report.py`, `docs/evals.md` and the admin Evals screen (which still reads the old name from older stored results).

### Scorecard now
| Area | Before | Now | Why |
|---|---|---|---|
| Docs accuracy | 7 | 8 | the false claims are fixed and a lint stops a controls row from citing a test that does not exist |
| Security | 8 | 8 | worker/API network split and parser refusal added, but only checked statically |
| Evals honesty | 8 | 8 | CI now runs the stack leak layer; datasets are still small and fake-provider based |
| Others | unchanged | | |

Verdict unchanged: **ready for demo only**. Open: K-21 only (not verifiable here).

## Re-audit 4 (K-14, K-16, K-18)

Three more findings fixed, one commit each: `01fc799` K-14, `8d1e6ab` K-16, `728a4ce` K-18 (and `1d27f1b`, which formats the regenerated TypeScript clients so CI's format check passes). **All 103 audit tests still pass** (93 static, 10 integration).

| ID | Was | Now | Proof |
|---|---|---|---|
| K-14 (Low, UNVERIFIED) | a 4-digit PIN was allowed; 5 wrong tries locked the account for a flat hour; the helper was told on every lock | a PIN must be exactly 6 digits and not easy (a run, a repeated block); the first lock is 5 minutes and each lock in a row doubles (cap 6 hours); a right PIN, a new PIN or a quiet day resets it; the helper is told once a day, not once per lock (migration `0017`) | `tests/integration/test_phone_pin_lock.py` (5 tests, real database and hash, fixed clock); `tests/unit/test_phone.py` |
| K-16 (Low) | `/readyz` published which checks, providers and features were on; it was exempt from the rate limit; it re-verified every skill signature per call and blocked the event loop while the proxy was down; `/metrics` was open (nginx forwards `/api/metrics`) | `/readyz` says only `{"ready": true/false}`; the detail is `GET /admin/health` (admin only); the signature check is remembered 30 s and the proxy check runs in a thread; probes have their own limit (120 a minute); `/metrics` needs `METRICS_TOKEN` as a bearer token and is a 404 in production without one | `tests/integration/test_health.py`, `tests/unit/test_health_exposure.py` |
| K-18 (Low) | 20 `pnpm audit` advisories (4 critical, 1 high) in dev tools; CI audited production dependencies only | vite 6.4.6 and vitest 4.1.12 in both apps: 1 advisory (4 entries) left, all `glob`/`minimatch` inside `workbox-build`, now overridden for that package; `pnpm audit` reports none; a new CI job audits everything and may fail without blocking | `pnpm audit`: "No known vulnerabilities found"; the PWA builds and its service worker precaches 11 shell files (the count before the bump was not compared) |

### What K-14 does not settle
- **The lock is still per account, not per caller.** The caller number is the only source a call has, and it is exactly what a spoofer copies, so a lock keyed on it cannot tell the attacker from the owner, and with no lock a spoofer could guess without limit. What changed is the harm: the first lock lasts minutes instead of an hour, it stops only the phone channel, and the owner ends it by setting a new PIN in the app. The doubling does make a persistent spoofer's later locks longer (up to 6 hours); that is the price of keeping guesses to about 5 per lock.
- **PINs set before this change keep working** with 4 or 5 digits until the user changes them. Nothing yet asks them to.
- The audit's suggested test ("5 wrong PINs from caller A do not lock caller B") is covered for two *accounts*; for two callers of one account it cannot hold, for the reason above.

### What K-16 does not settle
- `/healthz` is still public and says `ok`; that is all a liveness probe needs.
- Nothing checks `/metrics` from a running nginx container (no Docker here).
- An operator who used `/readyz`'s detail (providers, features) must now sign in as an admin and use `/admin/health`.

### What K-18 does not settle
- This is a toolchain major bump (vite 5 to 6, vitest 2 to 4). The unit, build, lint, type, end-to-end and accessibility checks pass, but nothing was run in a real browser against the production nginx image.
- The `glob` override targets `workbox-build` only. A repo-wide override was tried first and broke `eslint-plugin-jsx-a11y` (it calls `minimatch` as a function). `vite-plugin-pwa` has no newer release that drops the old `glob`, so the override stays until it does.
- The new CI job has not run yet; it runs on the next push.

### Results (final gate on `728a4ce`)
| Check | Result |
|---|---|
| Unit | 1020 passed |
| Integration | 182 passed, 1 skipped (needs Docker) |
| End to end | 8 passed |
| Evals | 13 of 13 pass |
| Frontend | admin 25, PWA 92 passed; `pnpm audit` clean |
| Audit tests | 103 of 103 pass (route map regenerated: it now includes `/admin/health`) |
| ruff, ruff format, mypy strict, import-linter (21 contracts), gitleaks | clean |

### Tests I changed
Not `audit/tests`, but tests that asserted the old behaviour:
- `tests/integration/test_phone.py`: PINs are now 6 digits (`4826` to `482619`, and so on); a 6-digit PIN needs no `#`.
- `tests/unit/test_phone.py`: the accepted and rejected PIN lists.
- `tests/unit/test_ip_limit.py`: `test_exempt_paths_never_count` became `test_probes_are_limited_in_their_own_bucket`; `/healthz` maps to the new `HEALTH` bucket instead of `None`.
- `tests/integration/test_slice.py`: the `/readyz` assertion now expects `{"ready": true}`; the old detail checks moved to `test_health.py` against `/admin/health`.
- `apps/pwa/src/app.test.tsx`: the PIN screen test uses 6-digit PINs.

### Scorecard now
| Area | Before | Now | Why |
|---|---|---|---|
| Security | 8 | 8 | phone PIN and health endpoints tightened; the lock is still per account and nothing was tried against a real phone provider |
| Reliability | 7 | 7 | the readiness probe no longer blocks the event loop |
| Code quality | 8 | 8 | dev toolchain current; one override to remove when `vite-plugin-pwa` allows |
| Others | unchanged | | |

Verdict unchanged: **ready for demo only**. Open: K-19, K-22, K-23.

(Original audit, as first written, follows.)

## Executive summary
- **Verdict: Ready for demo only.** Not ready for real users.
- The core design is real and well tested: Ed25519 single-use tokens bound to values, a deterministic yes/no matcher, a pure planner, import-linter boundaries, signed skills, a deny-by-default proxy. 737 unit, 143 integration, 8 E2E tests and 13/13 eval suites pass; gitleaks and pip-audit are clean; every route either rejects anonymous callers or is public by design; cross-user access to documents, forms, runs and receipts is refused.
- Three High findings undermine the headline guarantee in the stated threat model: the executor worker holds the JWT secret (K-01), the document parser sits beside the Guard signing key without real isolation (K-02), and `KURAL_ENV` defaults to `dev`, so dev-login is open by default (K-03).
- Several documented controls are weaker than documented: admin role comes from the token not the DB (K-04), a write can be authored as `risk: read` and the Forge summary hides it (K-05/K-06), the audit chain is not tamper-proof against the app's own DB role (K-07).
- Nothing here was tested against real WhatsApp, telephony, speech/LLM providers, a real device, Docker, or real websites.

## Scorecard (0-10)
| Area | Score | Why |
|---|---|---|
| Core guarantees | 7 | Token/confirm/planner/import boundaries hold under 52 adversarial tests; K-01, K-02, K-05/06 give indirect routes around them |
| Security | 5 | Good primitives (WebAuthn UV, HMAC webhooks, AES-GCM, RBAC 404s) but fail-open default, shared secrets, unhardened API, no CSP header, shared rate bucket |
| Privacy | 7 | No audio stored, last-4 only, field encryption, erasure works for tested tables; retention sweep has gaps (K-12/K-13) |
| Accessibility | 7 | axe clean on every screen in E2E, 48 px targets, live regions, reduced motion; nothing tested with real TalkBack/NVDA |
| Reliability | 7 | Fail-closed error handling, post-conditions, drift fuzzer; unaided drift survival 66.7%, modal overlay unrepaired |
| Evals honesty | 8 | Docs state limits (no WER without audio); suites real; datasets small and fake-provider based |
| Code quality | 8 | mypy strict, 21 import contracts, small typed modules; 213 `Any` mentions, 35 `type: ignore` |
| Docs accuracy | 7 | 295/295 test references resolve; a few false claims (K-19) |
| Portfolio readiness | 8 | Strong architecture, security story and docs; clone-to-demo path unverified here |

## Findings by severity
Critical 0 | High 3 | Medium 7 | Low 9 | Info 3 (22 total)

## Findings table
| ID | Severity | Area | Title | File:line | Status |
|---|---|---|---|---|---|
| K-01 | High | Sandbox/Core guarantee | Executor worker holds the JWT secret, field-encryption keys, audit pepper and DB-owner credentials | `docker-compose.yml` 51-70 (worker env) | CONFIRMED |
| K-02 | High | Sandbox | Document parser child can read the API process's environment (Guard signing keys) and open network sockets; API container is not hardened | `kural/documents/extract.py` extract.py:37-60 | CONFIRMED |
| K-03 | High | AuthN | KURAL_ENV defaults to 'dev', which enables unauthenticated /auth/dev-login (account takeover by display name, admin creation) | `kural/core/config.py` config.py:17,237-238 | CONFIRMED |
| K-04 | Medium | AuthZ | Admin role is read from the JWT claim, not the database per request (docs and CLAUDE.md say the opposite) | `kural/api/deps.py` deps.py:25-45,108-111 | CONFIRMED |
| K-05 | Medium | Core guarantee | Schema accepts click/select/upload steps declared risk: read, which skips the Guard entirely | `kural/contracts/skill.py` skill.py:170-215 | CONFIRMED |
| K-06 | Medium | Forge review | Forge risk summary does not flag a write->read downgrade | `kural/forge/risk.py` 38-79 | CONFIRMED |
| K-07 | Medium | Audit log | Audit chain is tamper-evident only against naive edits: unkeyed hash, no external anchor, owner role can disable the append-only triggers | `kural/audit/chain.py` chain.py:56-75 | CONFIRMED |
| K-08 | Medium | Abuse/Availability | Behind the PWA nginx every user shares one rate-limit bucket (no X-Forwarded-For, TRUSTED_PROXIES empty) | `infra/docker/nginx.conf` nginx.conf:12-14 | CONFIRMED |
| K-09 | Medium | Infra defaults | Redis has no password, Postgres uses kural:kural, API port bound on all interfaces | `docker-compose.yml` 12-48 | CONFIRMED |
| K-10 | Medium | Cost abuse | One free account can exhaust the global daily STT budget | `kural/core/config.py` 131,183 | CONFIRMED |
| K-11 | Low | Web security | nginx sends no Content-Security-Policy or HSTS header (CSP only as <meta>, which cannot set frame-ancestors) | `infra/docker/nginx.conf` nginx.conf:1-20 | CONFIRMED |
| K-12 | Low | Privacy/Retention | Retention sweep misses tables with expiry columns (otp_attempts, sessions, guardian_requests) | `kural/executor/tasks.py` 378-400 | CONFIRMED |
| K-13 | Low | Privacy/Erasure | erase_user does not cover forge_recordings and other author-keyed Forge rows | `kural/consent/deletion.py` 40-120 | UNVERIFIED |
| K-14 | Low | AuthN (phone) | Phone PIN lockout is per account: a caller who spoofs the victim's number can lock them out and trigger helper alerts; 4-digit PINs allowed | `kural/conversation/phone_pin.py` 9-10,32,59-69 | UNVERIFIED |
| K-15 | Low | Scam shield / Live skills | Built-in OFFICIAL_DOMAINS list disagrees with the live skill's domains; real-world correctness of both is unverified offline | `kural/guard/scam_shield.py` scam_shield.py:14 | UNVERIFIED |
| K-16 | Low | Info leak/DoS | /readyz and /metrics are unauthenticated; /readyz is exempt from rate limiting and re-verifies all skill signatures per call | `kural/api/routers/health.py` health.py:36- | CONFIRMED |
| K-17 | Low | Input handling | HardeningMiddleware crashes (500) on a non-numeric Content-Length and buffers the whole body before checking size | `kural/api/middleware.py` 44-49 | CONFIRMED |
| K-18 | Low | Dependencies | 20 pnpm advisories (4 critical) in dev tooling; CI only audits --prod | `apps/admin/package.json` - | CONFIRMED |
| K-19 | Low | Docs accuracy | Documentation claims that the code does not meet | `CLAUDE.md` CLAUDE.md:104 | CONFIRMED |
| K-20 | Info | Evals honesty | Evals are real and pass, but datasets are small, fake-provider based, and some layers are not run by default | `evals/` - | CONFIRMED |
| K-21 | Info | Not verifiable here | Items that could not be verified in this sandbox | `-` - | UNVERIFIED |
| K-22 | Info | Infra | beat service has no resource limits (worker and sandbox have) | `docker-compose.yml` beat service | CONFIRMED |

## Finding details
### K-01 - Executor worker holds the JWT secret, field-encryption keys, audit pepper and DB-owner credentials
**Severity:** High | **Area:** Sandbox/Core guarantee | **Status:** CONFIRMED

- **Where:** docker-compose.yml (51-70 (worker env); kural/core/config.py:23)
- **Evidence:** `docker compose config` renders JWT_SECRET (64 chars), FIELD_ENCRYPTION_KEYS, AUDIT_PEPPER, DATABASE_URL (kural:kural owner) into the worker; only GUARD_SIGNING_KEYS/SKILL_SIGNING_KEY are blanked. Settings require jwt_secret in every process. test_A01/test_A01b fail.
- **Impact:** The design premise is that a compromised executor cannot approve anything. With the JWT secret a compromised worker can forge any user's access token and call POST /runs/{id}/steps/{step}/confirm; the Guard then mints the user token itself. For write steps this is self-approval. It can also decrypt profile fields and, as DB owner, disable the audit triggers. Needs prior code execution in the worker, so High, not Critical.
- **Fix:** Give the worker its own minimal settings model (no jwt_secret, no field keys except the profile-decrypt key it needs, no audit pepper); run it under a DB role limited to the tables the executor touches; add a startup assertion that the worker's env contains none of the API-only secrets.
- **Test that proves the fix:** audit/tests/test_b_infra_static.py::test_A01_*, ::test_A01b_* (fail today)

### K-02 - Document parser child can read the API process's environment (Guard signing keys) and open network sockets; API container is not hardened
**Severity:** High | **Area:** Sandbox | **Status:** CONFIRMED

- **Where:** kural/documents/extract.py; kural/documents/_child.py:7-8; docker-compose.yml:41-50 (extract.py:37-60; _child.py:7-8; compose api service)
- **Evidence:** The child only gets rlimits and a scrubbed OWN env (extract.py:37-60). As uid 65534 it still read /proc/<ppid>/environ and opened a socket (`environ_readable=True socket=ok`). The `api` service has no read_only/cap_drop/no-new-privileges/limits and holds GUARD_SIGNING_KEYS while parsing hostile PDFs/images (PyMuPDF, Pillow, Tesseract). _child.py's docstring claims 'no network, no database, no keys'. test_A07/A07b/A07c fail.
- **Impact:** A parser exploit in an uploaded PDF/photo (WhatsApp media included) gives code execution next to the Guard private key: it can mint any token. This defeats guarantee #1 through the document path.
- **Fix:** Run the child in its own PID+net namespace (bwrap/unshare or a separate no-key container), or drop the key from the parsing process; add seccomp + read_only/cap_drop to the api service; keep the parse worker key-less like the executor.
- **Test that proves the fix:** audit/tests/test_c_sandbox_audit_chain.py::test_A07b_*, ::test_A07c_*; test_b_infra_static.py::test_A07_*

### K-03 - KURAL_ENV defaults to 'dev', which enables unauthenticated /auth/dev-login (account takeover by display name, admin creation)
**Severity:** High | **Area:** AuthN | **Status:** CONFIRMED

- **Where:** kural/core/config.py; kural/api/routers/auth.py (config.py:17,237-238; auth.py:166-190)
- **Evidence:** Fresh `Settings()` with no env prints `dev True`. dev-login takes only a display_name: an existing name returns that user's session; a new name with admin:true creates an admin. Compose publishes the API on 0.0.0.0:8000. Settings has no prod-only fail-fast (E3, E3b, test_A02).
- **Impact:** A deployment that forgets KURAL_ENV=prod is fully open: any caller becomes any user or an admin. A security control that fails open.
- **Fix:** Make the default 'prod' (or require KURAL_ENV explicitly); refuse to start with dev-login enabled when a non-loopback bind or real provider keys are present; prod validator for secrets and public keys.
- **Test that proves the fix:** audit/tests/integration/test_e_authz_privacy.py::test_E3_*; test_b_infra_static.py::test_A02_*

### K-04 - Admin role is read from the JWT claim, not the database per request (docs and CLAUDE.md say the opposite)
**Severity:** Medium | **Area:** AuthZ | **Status:** CONFIRMED

- **Where:** kural/api/deps.py; kural/forge/community.py (deps.py:25-45,108-111; community.py:65)
- **Evidence:** `admin_user` trusts `claims['adm']`. Demoting a user in the DB leaves the old token working: GET /admin/audit/verify returned 200 after is_admin=false (E4). CLAUDE.md:104 and docs/api.md:149 claim roles come from the DB per request.
- **Impact:** A demoted or compromised admin keeps admin (including Forge and publishing paths that only check the claim) for up to the access-token lifetime (15 min). Mitigated: signing needs a fresh passkey step-up.
- **Fix:** Resolve is_admin (and Forge roles) from the DB in `current_user`/`admin_user`, cached for seconds; or revoke the session family on demotion.
- **Test that proves the fix:** audit/tests/integration/test_e_authz_privacy.py::test_E4_*

### K-05 - Schema accepts click/select/upload steps declared risk: read, which skips the Guard entirely
**Severity:** Medium | **Area:** Core guarantee | **Status:** CONFIRMED

- **Where:** kural/contracts/skill.py; kural/executor/engine.py (skill.py:170-215; engine.py:387 _authorise (only write/irreversible))
- **Evidence:** A skill with a submit click marked `risk: read` validates and runs without any token (test_F_click_submit_marked_read_is_accepted_by_schema fails). Risk is author-declared; no structural rule ties action kinds to a minimum risk.
- **Impact:** The guarantee holds only if review/signing catches a mislabelled step. A malicious or careless contributor skill, or a repair, can hide a write as a read.
- **Fix:** In `Step` validation: click on a non-allow-listed 'safe' target, select, upload, fill with a value => at least `write` unless the step type is explicitly a read-only navigation; compiler already defaults to write, enforce it in the schema.
- **Test that proves the fix:** audit/tests/test_a_core_guarantees.py::test_F_click_submit_marked_read_is_accepted_by_schema

### K-06 - Forge risk summary does not flag a write->read downgrade
**Severity:** Medium | **Area:** Forge review | **Status:** CONFIRMED

- **Where:** kural/forge/risk.py (38-79)
- **Evidence:** summarise() lists steps whose NEW risk is a write risk; a step changed from write to read disappears from the review summary (test_F_forge_risk_summary_flags_downgrade_write_to_read fails).
- **Impact:** The one change a reviewer most needs to see is the one that is not shown. Combined with K-05 it is a path to an unconfirmed write.
- **Fix:** Report any risk change in either direction, highlighted when risk decreases; block publish without an explicit reviewer acknowledgement.
- **Test that proves the fix:** audit/tests/test_a_core_guarantees.py::test_F_forge_risk_summary_flags_downgrade_write_to_read

### K-07 - Audit chain is tamper-evident only against naive edits: unkeyed hash, no external anchor, owner role can disable the append-only triggers
**Severity:** Medium | **Area:** Audit log | **Status:** CONFIRMED

- **Where:** kural/audit/chain.py; kural/db/migrations/versions/0001_initial_schema.py (chain.py:56-75; 0001:264-295)
- **Evidence:** Tail truncation and a full re-hash both pass verify_chain (test_A14). The connecting role (table owner, same one used by API and worker) can `ALTER TABLE audit_log DISABLE TRIGGER USER` (E7). The least-privilege `kural_app` role is optional and not created by compose. `detail` is stored outside the hash (K-07b, Low).
- **Impact:** 'Append-only, hash-chained' holds against accidents and casual edits, not against anyone with the app DB credentials (see K-01).
- **Fix:** HMAC the chain with a key the DB role cannot read; periodically publish the head hash outside the DB (log line + file); run API/worker as a non-owner role with INSERT/SELECT only; include `detail` in the hashed payload.
- **Test that proves the fix:** audit/tests/test_c_sandbox_audit_chain.py::test_A14_*; integration test_E7_*

### K-08 - Behind the PWA nginx every user shares one rate-limit bucket (no X-Forwarded-For, TRUSTED_PROXIES empty)
**Severity:** Medium | **Area:** Abuse/Availability | **Status:** CONFIRMED

- **Where:** infra/docker/nginx.conf; kural/guard/ip_limit.py (nginx.conf:12-14)
- **Evidence:** Only Upgrade/Connection/Host headers are proxied; the limiter keys on the socket IP, i.e. nginx. Auth limit 20/min total (test_A09 fails).
- **Impact:** One script exhausts login/OTP for everybody; conversely per-IP limiting protects nobody.
- **Fix:** Forward X-Forwarded-For/X-Real-IP, set TRUSTED_PROXIES to the nginx address, add per-account limits.
- **Test that proves the fix:** audit/tests/test_b_infra_static.py::test_A09_*

### K-09 - Redis has no password, Postgres uses kural:kural, API port bound on all interfaces
**Severity:** Medium | **Area:** Infra defaults | **Status:** CONFIRMED

- **Where:** docker-compose.yml (12-48)
- **Evidence:** Redis runs `redis-server --save '' --appendonly no` without requirepass; secrets (30 s), nonces and pending state live there. test_A08 and the published-port test fail.
- **Impact:** Anyone on the network of a non-local deployment can read in-flight secrets or reset replay nonces. The repo says 'local only', so Low for a laptop, Medium the moment it is hosted.
- **Fix:** requirepass + env-provided DB password; bind 127.0.0.1 by default; prod validator refuses default credentials.
- **Test that proves the fix:** audit/tests/test_b_infra_static.py::test_A08_*, ::test_api_published_port_*

### K-10 - One free account can exhaust the global daily STT budget
**Severity:** Medium | **Area:** Cost abuse | **Status:** CONFIRMED

- **Where:** kural/core/config.py (131,183)
- **Evidence:** voice_stt_per_min=40 -> 57,600 calls/day for one user vs spend_daily_stt_calls=50,000 global cap. Self-signup is open (passkey, IP limits only). Established by arithmetic on the shipped defaults, not by a load test.
- **Impact:** Voice stops for every user (denial of service / paid-API cost), by design of the cap.
- **Fix:** Per-user daily caps well under the global cap; sign-up friction (phone verification); alerting on a single-user share of spend.
- **Test that proves the fix:** new unit test: simulate one user at the per-minute limit for 24 h against the cap

### K-11 - nginx sends no Content-Security-Policy or HSTS header (CSP only as <meta>, which cannot set frame-ancestors)
**Severity:** Low | **Area:** Web security | **Status:** CONFIRMED

- **Where:** infra/docker/nginx.conf; apps/pwa/index.html (nginx.conf:1-20)
- **Evidence:** test_A10 fails; Permissions-Policy has `camera=()` while Documents/Form use `<input capture>` (likely unaffected, UNVERIFIED on a device).
- **Impact:** Clickjacking protection and defence in depth missing; low because the app has no inline scripts and X-Frame-Options-style protection should be checked.
- **Fix:** Send CSP (incl. frame-ancestors 'none'), HSTS (behind TLS) and X-Content-Type-Options from nginx.
- **Test that proves the fix:** test_b_infra_static.py::test_A10_*

### K-12 - Retention sweep misses tables with expiry columns (otp_attempts, sessions, guardian_requests)
**Severity:** Low | **Area:** Privacy/Retention | **Status:** CONFIRMED

- **Where:** kural/executor/tasks.py (378-400)
- **Evidence:** purge_expired() covers run_files, receipts, channel_messages, documents, form_sessions. A 399-day-expired otp_attempts row survived the sweep (E8). sessions and guardian_requests also carry expires_at and are only removed on account erasure.
- **Impact:** Pseudonymous contact hashes and session metadata kept indefinitely; contradicts data-minimisation claims.
- **Fix:** Add the three tables to purge_expired (and a test per expiry column).
- **Test that proves the fix:** audit/tests/integration/test_e_authz_privacy.py::test_E8_*

### K-13 - erase_user does not cover forge_recordings and other author-keyed Forge rows
**Severity:** Low | **Area:** Privacy/Erasure | **Status:** UNVERIFIED

- **Where:** kural/consent/deletion.py (40-120)
- **Evidence:** Programmatic diff of user-linked tables vs erase_user: forge_recordings.author_id, forge_reviews, forge_submissions, skill_translations, skills.author_id/reviewer_id are not erased (reviews/submissions are documented as retained and anonymised; recordings are not mentioned). Dynamic delete test for seeded user data PASSED (users row anonymised, no keyed rows left).
- **Impact:** Only matters if recordings contain personal data; the recorder is designed not to store values. UNVERIFIED which.
- **Fix:** Document or erase forge_recordings; add a test enumerating every user-linked table against an explicit keep-list.
- **Test that proves the fix:** extend test_E6 with a Forge contributor

### K-14 - Phone PIN lockout is per account: a caller who spoofs the victim's number can lock them out and trigger helper alerts; 4-digit PINs allowed
**Severity:** Low | **Area:** AuthN (phone) | **Status:** UNVERIFIED

- **Where:** kural/conversation/phone_pin.py (9-10,32,59-69)
- **Evidence:** Code reading (lockout on the account row, 5 failures -> 1 h). Not exercised dynamically against a spoofed-caller scenario.
- **Impact:** Nuisance/lockout DoS; 4-digit PIN offline-guessable if the hash leaks (Argon2id 19 MiB mitigates).
- **Fix:** Require 6 digits; lock per (account, source) with an exponential back-off; notify helper once per window.
- **Test that proves the fix:** unit test: 5 wrong PINs from caller A do not lock caller B's channel session

### K-15 - Built-in OFFICIAL_DOMAINS list disagrees with the live skill's domains; real-world correctness of both is unverified offline
**Severity:** Low | **Area:** Scam shield / Live skills | **Status:** UNVERIFIED

- **Where:** kural/guard/scam_shield.py; skills/live/tnpdcl_bill_status.yaml (scam_shield.py:14; skill official_domains)
- **Evidence:** check_url('https://www.tnpdcl.org/') returns 'unknown' while the live skill lists www.tnpdcl.org and www.tnebltd.gov.in as official (test_A17 fails). tos_reviewed is a self-asserted YAML record dated 2026-12-06; I could not fetch the sites to verify.
- **Impact:** Scam shield may call a legitimate official link 'unknown'; if the skill domain were wrong the allow-list would trust it.
- **Fix:** Single source of truth for official domains (registry file) used by skills, scam shield and proxy ACL; human verification record with evidence link.
- **Test that proves the fix:** audit/tests/test_d_scam_shield.py::test_A17_*

### K-16 - /readyz and /metrics are unauthenticated; /readyz is exempt from rate limiting and re-verifies all skill signatures per call
**Severity:** Low | **Area:** Info leak/DoS | **Status:** CONFIRMED

- **Where:** kural/api/routers/health.py (health.py:36-)
- **Evidence:** Route map: both routes have no dependency; readyz reports provider and feature names.
- **Impact:** Reconnaissance and a cheap amplification path.
- **Fix:** Return minimal ok/not-ok to the public; detailed status behind a token or internal network; cache the signature check.
- **Test that proves the fix:** route-map test with an allow-list of public routes (E2b) plus a content test for /readyz

### K-17 - HardeningMiddleware crashes (500) on a non-numeric Content-Length and buffers the whole body before checking size
**Severity:** Low | **Area:** Input handling | **Status:** CONFIRMED

- **Where:** kural/api/middleware.py (44-49)
- **Evidence:** `int(content-length)` unguarded: ValueError -> 500 in-app (E9). Real servers reject malformed Content-Length before the app (h11), so practical exposure is low; body is read in full before the post-read size check for chunked requests.
- **Impact:** Robustness; potential memory pressure for chunked bodies.
- **Fix:** try/except -> 400; enforce a streaming limit.
- **Test that proves the fix:** audit/tests/integration/test_e_authz_privacy.py::test_E9_*

### K-18 - 20 pnpm advisories (4 critical) in dev tooling; CI only audits --prod
**Severity:** Low | **Area:** Dependencies | **Status:** CONFIRMED

- **Where:** apps/admin/package.json; apps/pwa/package.json (-)
- **Evidence:** `pnpm audit`: vite/vitest/tinypool/@vitest/mocker/glob/minimatch via apps/admin and apps/pwa (vite-plugin-pwa). `pnpm audit --prod`: 0. pip-audit: 0. gitleaks full history (73 commits): 0.
- **Impact:** Developer-machine/CI risk only (dev server RCE, test worker prototype pollution); not shipped in the built apps.
- **Fix:** Bump vite/vitest; add a non-blocking full `pnpm audit` job.
- **Test that proves the fix:** CI job

### K-19 - Documentation claims that the code does not meet
**Severity:** Low | **Area:** Docs accuracy | **Status:** CONFIRMED

- **Where:** CLAUDE.md; docs/api.md; kural/documents/_child.py; README.md (CLAUDE.md:104; api.md:149; _child.py:7-8; README.md:1)
- **Evidence:** 'Roles come from the database per request' (false, K-04); parser child 'no network, no database, no keys' (not enforced, K-02); README title still 'Kural v1'; `test_executor_has_no_minting_code_path` is a string grep (the import contract is the real control). All 295 test names and 186 file references in docs/security-controls.md do resolve.
- **Impact:** Overstates assurance to reviewers and auditors.
- **Fix:** Fix the claims or the code; replace string-grep tests with import-graph assertions.
- **Test that proves the fix:** doc-claim lint in CI

### K-20 - Evals are real and pass, but datasets are small, fake-provider based, and some layers are not run by default
**Severity:** Info | **Area:** Evals honesty | **Status:** CONFIRMED

- **Where:** evals/ (-)
- **Evidence:** 13/13 suites PASS. injection 27 pages; drift 50 runs (66.7% unaided, 84.4% repaired, modal_overlay 0%); dialect 212 typed lines with a keyword planner (intent 84.4%, WER not measured - stated honestly in docs/evals.md); latency uses fake providers; leak scan stack layer `ran: false` in `make eval`; documents has 3 documents; the `wrong_values: 1` metric counts a non-confident photo variant (confident_wrong is empty), a confusing name. No metric in the docs lacked code.
- **Impact:** Evidence supports 'works on the practice site', not real-world accuracy.
- **Fix:** Run the stack leak layer in CI; record real dialect audio WER; rename metric.
- **Test that proves the fix:** -

### K-21 - Items that could not be verified in this sandbox
**Severity:** Info | **Area:** Not verifiable here | **Status:** UNVERIFIED

- **Where:** - (-)
- **Evidence:** No Docker daemon: `make up`, Squid egress denial from the worker, container runtime hardening, compose-smoke, the Windows start.ps1 (only dry-run with a fake docker), clone-to-demo in 15 minutes, real TalkBack/NVDA, real WhatsApp/telephony/STT providers.
- **Impact:** Egress isolation and container hardening are verified by config reading and CI, not by me.
- **Fix:** See manual checks in REPORT.md.
- **Test that proves the fix:** -

### K-22 - beat service has no resource limits (worker and sandbox have)
**Severity:** Info | **Area:** Infra | **Status:** CONFIRMED

- **Where:** docker-compose.yml (beat service)
- **Evidence:** Resource-limit assertion for beat relaxed in test_b_infra_static (read-only/cap_drop present).
- **Impact:** Minor.
- **Fix:** Add mem/cpu limits.
- **Test that proves the fix:** -

## Claims check
| Claim | Verdict | Evidence |
|---|---|---|
| No write without a Guard token | Works | Token matrix (no token, expired, replay, value swap, wrong run/step/user, tampered payload/signature, guardian-only) all refused; but see K-05 (risk:read) |
| Ed25519, executor holds only the public key | Works | `GUARD_SIGNING_KEYS` blank in worker; import contract; but worker has the JWT secret (K-01) |
| Deterministic yes/no, fail-closed | Works | `guard/confirm.py`, negation/mixed/low-confidence/silence tests; no LLM or network imports |
| Planner proposes only `{skill_id, slots}`, pure | Works | Import test, strict validation rejects unknown skill/slot |
| Page/document text never reaches the planner | Works (static + evals) | Injection 27/27, leak suite 0 hits, documents grounding 36/36 |
| Secrets only via the secure path, per channel | Works | Canary tests for PWA, WhatsApp chat and phone DTMF; leak eval in-process layer. Stack layer not in `make eval` (K-20) |
| Receipts / "what did you do" from real record | Works | Receipts encrypted, replay tied to run; cross-user replay refused |
| Append-only hash-chained audit | Partial | Triggers + chain detect naive edits; owner can disable triggers, tail truncation undetected (K-07) |
| Sandboxed browsers behind egress allow-list | Partial / UNVERIFIED | Compose/squid config is deny-by-default and worker is hardened; no Docker here to test denial |
| Roles from the DB per request | Missing | K-04 |
| Document parsing is isolated (no network/keys) | Fake (comment only) | K-02 |
| Prod fails fast on bad config | Partial | Secret length/public keys required; no prod mode guard (K-03) |
| Retention and delete-my-data | Partial | Erasure passes for seeded data; sweep misses 3 tables (K-12) |
| WCAG 2.2 AA | Partial | Automated axe + keyboard E2E pass; no assistive-tech test |
| Explore mode makes 0 writes | Works (eval) | 12 adversarial cases, 0 writes, 0 traps fetched |
| Local mode makes 0 cloud calls | Works (eval) | 0 outside connections, 6/6 cloud configs refused |
| New languages blocked until reviewed | Works | `languages_available: 0`, false-yes 0 |
| Eval numbers in docs are produced by code | Works | Every number traced to `evals/results/latest.json` |

## What is genuinely good (keep)
- Token design: values-hash binding, 60 s TTL, nonce claimed last, Guard recomputes the read-back itself.
- Confirmation matcher that fails closed in every language and channel.
- Import-linter contracts that make the planner/executor/forge-sandbox separations structural.
- Worker, sandbox and beat containers: read-only, cap_drop, no-new-privileges.
- WebAuthn with user verification; WhatsApp HMAC verify that rejects when no secret is set; channels that refuse to take secrets in chat.
- Forge RBAC returning 404 for invisible objects; two-person rule with step-up signing.
- Honest evals and documentation of limits; 0 production dependency advisories; clean secret history.

## Manual checks for the developer
1. **TalkBack (Android) and NVDA/Chrome (Windows):** with the app at 5173, sign in with a passkey; hold-to-talk by keyboard (Space) and by touch; confirm a write via the alertdialog (focus must start on No; Escape = No); secret entry keypad; Documents camera capture (`<input capture>` vs nginx `camera=()`); Reminders; Form copilot; Tamil and English `lang` pronunciation of numbers.
2. **Docker:** `docker compose up`, then from inside the worker container `curl https://example.com` must fail; confirm the `api` container user and read-only state; confirm Squid denies a non-allow-listed host.
3. **Clean-clone timing:** time `scripts/windows/start.ps1` on a Windows laptop and `make setup keys up migrate seed` on Linux/macOS.
4. **Real providers (in a private account):** WhatsApp webhook signature, template approval, 24-hour window; telephony DTMF not appearing in provider recordings; Sarvam STT/TTS with no-retention terms.
5. **Real sites:** verify official domains and ToS/CAPTCHA decision for each live skill by hand; the repository's `tos_reviewed` record is self-asserted.
