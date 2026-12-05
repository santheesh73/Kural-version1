# Security controls

| # | Control | Implementation | Tests |
|---|---|---|---|
| 1 | Versioned keys from env only; separate Guard / skill / field / pepper keys | `kural/crypto/keyring.py`, `scripts/gen_keys.py`, `.gitignore` | `test_keyring_parse_rejects_bad_length`, gitleaks (CI) |
| 2 | Field encryption AES-256-GCM, HKDF per-field subkeys, field name as AAD, rotation | `kural/crypto/fields.py` | `test_roundtrip`, `test_field_binding`, `test_tamper_detected`, `test_key_rotation` |
| 3 | Confirmation tokens: Ed25519, bound, 60 s, single-use nonce (Redis SET NX), constant-time compares | `kural/guard/tokens.py`, `kural/guard/minting.py` | `tests/unit/test_tokens.py` (all), `test_submit_succeeds_once_then_replay_blocked` |
| 4 | Only Guard mints; executor has public key only | import-linter contract, `docker-compose.yml` worker env, `kural/executor/tasks.py` | `test_import_linter_contracts_pass`, `test_executor_has_no_minting_code_path`, integration worker runs without the key |
| 5 | Executor recomputes `values_hash` from typed values | `kural/executor/engine.py::_authorise` | `test_write_with_token_for_different_values_blocked`, `test_submit_blocked_with_token_for_other_values` |
| 6 | Irreversible = user + guardian | `kural/guard/tokens.py::required_kinds` | `test_irreversible_requires_both`, `test_irreversible_requires_guardian`, `test_user_token_cannot_stand_in_for_guardian` |
| 7 | Deterministic confirmation matcher (NFC, negations, fail closed) | `kural/guard/confirm.py` | `tests/unit/test_confirm.py` |
| 8 | Read-back from skill + values only; digits spoken; PII last4 | `kural/guard/readback.py` | `test_readback_masks_pii`, `test_digits_spoken` |
| 8a | Guard-side binding: Guard resolves values itself, builds read-back + `values_hash`, mints only for its own hash; executor hash mismatch → refuse + stop | `kural/guard/binding.py`, `kural/api/guard_service.py`, `kural/api/routers/runs.py::guard_check` | `tests/unit/test_binding.py`, `test_guard_readback_and_compromised_executor_hash_refused` |
| 9 | Policy: published + signed; host allow-list; redirect guard; rate limits | `kural/guard/policy.py`, `kural/skills/repository.py` | `test_redirect_off_allowlist_blocks`, `test_goto_host_must_be_allowlisted`, `test_rate_limit_per_user`, `test_skill_must_be_published_and_signed`, `test_check_host` |
| 10 | Lookalike detector | `kural/guard/scam_shield.py`, `POST /scam-check` | `tests/unit/test_scam_shield.py` |
| 11 | Redaction filter on all loggers (incl. uvicorn/celery) + events; JWT/token params | `kural/core/redaction.py`, `kural/core/logging.py`, `kural/executor/channels.py::sanitise_event` | `tests/unit/test_redaction.py` (incl. `test_filter_keeps_args_shape_for_uvicorn_access_formatter`), `test_secret_canary_never_leaks` |
| 12 | Skill signing + verify on every load; ACL consistency | `kural/crypto/signing.py`, `kural/skills/loader.py`, `scripts/sign_skill.py` | `tests/unit/test_signing.py` |
| 13 | Skill schema: semantic locators only, secret rules, template rules | `kural/contracts/skill.py` | `tests/unit/test_skill_schema.py` |
| 14 | Append-only hash-chained audit + DB trigger | `kural/audit/*`, migration `0001` | `tests/unit/test_audit.py`, `test_audit_chain_verifies` |
| 15 | Egress: Squid deny-by-default ACL from signed skills; worker on internal nets; browser route filter | `infra/squid/squid.conf`, `scripts/gen_proxy_acl.py`, `kural/executor/runner.py` | `test_executor_cannot_reach_non_allowlisted_host`, `test_squid_proxy_denies_non_allowlisted_host` |
| 16 | Executor sandbox: non-root, read-only FS, tmpfs, cap_drop ALL, no-new-privileges, limits; fresh context per run, closed in `finally`; downloads disabled + temp dir removed | `infra/docker/python.Dockerfile`, `docker-compose.yml`, `kural/executor/runner.py` | `scripts/compose_smoke.sh` (CI `compose-smoke`: uid, read-only FS, no capabilities, no Guard key, no direct internet, Squid 403/200); runner exercised by all integration tests |
| 17 | Secrets path: API → Redis 30 s → GETDEL → typed; only while step pending | `kural/api/routers/runs.py::submit_secret`, `kural/executor/channels.py` | `test_secret_canary_never_leaks`, `test_missing_secret_blocks` |
| 18 | Page text is data | `kural/executor/extractors.py`, engine | `test_bill_status_end_to_end`, `test_bad_values` |
| 19 | Planner validation; never fixes up | `kural/planner/validation.py` | `tests/unit/test_planner.py` |
| 20 | App hardening: CORS allow-list, CSP/HSTS/nosniff/Referrer/Permissions-Policy (mic=self), size cap, JSON-only, WS token in subprotocol not URL | `kural/api/middleware.py`, `kural/api/app.py`, `kural/api/routers/runs.py` | `test_api_hardening`, `test_jwt_and_token_params_redacted` |
| 21 | Cross-user isolation | `_own_run`, receipts queries | `test_cross_user_isolation` |
| 22 | Frontend: secret field one-time-code/numeric/uncontrolled/cleared; no API caching in SW; focus-trapped confirm (default No) | `apps/pwa/src/components/*`, `apps/pwa/public/sw.js` | `apps/pwa/src/app.test.tsx`, `e2e/tests/slice.spec.ts` |
| 23 | Supply chain | `pip-audit`, `pnpm audit`, `gitleaks` in CI | `.github/workflows/ci.yml` |
