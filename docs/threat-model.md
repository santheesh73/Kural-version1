# Threat model (v1 foundation)

## Assets
Users' service numbers and profile data; one-time secrets (PINs/OTPs); the ability to
submit forms on official sites in the user's name; receipts and audit history; signing
keys (Guard, skill); session tokens.

## Actors
Users (elderly/visually impaired, may mishear or be pressured); guardians; Kural admins;
malicious websites / phishing operators; attackers with page-content control (prompt
injection); network attackers; a compromised component (planner/LLM, executor, DB dump).

## Trust boundaries
1. Browser ↔ API (auth, CORS, hardening). 2. API (Guard, holds private key) ↔ worker
(public key only). 3. Worker ↔ internet (Squid ACL + browser route filter). 4. LLM/planner
↔ everything (planner is pure; output validated). 5. App ↔ DB (ciphertext PII, append-only
audit). 6. Skill authors ↔ runtime (signatures).

## Threats → controls → tests
| Threat | Controls | Tests |
|---|---|---|
| Prompt injection in page content | Page text only through typed parsers; planner never sees page text; skills are fixed signed steps; writes need user token | `test_bill_status_end_to_end` (injection string present, no submission), `test_bad_values`, `test_ignore_the_user_injection_is_not_confirmation` |
| Misheard intent | Planner proposes only; Guard-built read-back of exact values; deterministic yes/no matcher; ambiguous → ask again | `test_accept`, `test_negations`, `test_ambiguous`, `test_readback_masks_pii`, `test_submit_blocked_without_token` |
| Compromised executor misrepresents what it will submit | Guard computes read-back + `values_hash` independently from the signed skill and its own decrypted values; mints only for its hash; mismatch stops the run; executor emits no read-back | `test_guard_readback_and_compromised_executor_hash_refused`, `test_bound_slots_from_skill_only`, `test_executor_emits_no_readback` |
| LLM goes rogue | Strict proposal schema; unknown skill/slot rejected, not fixed; planner import contract | `test_unknown_skill_rejected`, `test_unknown_slot_rejected_not_fixed`, `test_llm_garbage_rejected`, `test_import_linter_contracts_pass` |
| Phishing / lookalike domains | Skill goto hosts must be allow-listed; redirect guard after every step; scam shield (homoglyph, typosquat, suspicious tokens) | `test_goto_host_must_be_allowlisted`, `test_redirect_off_allowlist_blocks`, `test_homoglyph_cyrillic`, `test_typosquat`, `test_suspicious_suffix_on_other_domain` |
| Credential theft | Secret one-time channel (30 s, read-once); redaction backstop; no secret in events/DB/LLM | `test_secret_canary_never_leaks`, `test_secret_never_in_events_audit_or_receipt`, `test_registered_secrets_never_survive` |
| Account takeover | Short-lived JWT sessions; dev login gated to dev; WebAuthn interfaces (TODO) | `test_api_hardening` |
| Guardian abuse | Guardian token separate kind; user token can't stand in; pairing codes stored hashed; scopes | `test_user_token_cannot_stand_in_for_guardian`, `test_irreversible_requires_guardian` |
| Cross-user leakage | Every run/receipt query scoped by user; same 404 for missing vs foreign | `test_cross_user_isolation` |
| Data breach (DB dump) | AES-256-GCM field encryption, per-field HKDF keys, receipts encrypted, last4 only plaintext | `test_field_binding`, `test_tamper_detected`, `test_secret_canary_never_leaks` (pg_dump) |
| Token replay / forgery | Ed25519; binds user/run/step/skill/version/values_hash; 60 s expiry; Redis SET NX nonce; executor recomputes hash; executor has no private key | `test_replay`, `test_expired`, `test_wrong_binding`, `test_tampered_payload`, `test_any_bitflip_rejected`, `test_submit_succeeds_once_then_replay_blocked`, `test_executor_has_no_minting_code_path` |
| Malicious skill update | Ed25519 skill signatures verified on every load; must be `published`; hosts must be in generated proxy ACL | `test_tampered_rejected`, `test_unsigned_rejected`, `test_host_missing_from_proxy_acl` |
| Audit tampering | Hash chain + peppered payload hashes; DB trigger rejects UPDATE/DELETE/TRUNCATE | `test_mutation_detected`, `test_deletion_detected`, `test_reorder_detected`, `test_audit_chain_verifies` |
| Data exfiltration by executor | Worker on internal networks only; Squid deny-by-default; browser route filter | `test_executor_cannot_reach_non_allowlisted_host`, `test_squid_proxy_denies_non_allowlisted_host`, `scripts/compose_smoke.sh` |
| Abuse / scraping | Per-user and per-domain rate limits (Redis); body-size cap; JSON-only | `test_rate_limit_per_user`, `test_api_hardening` |

## Residual risks / known gaps
- The Squid ACL and container sandbox are exercised by the `compose-smoke` CI job (real
  images); local development without Docker relies on the browser route filter.
- A fully compromised executor still controls its own browser. What it can no longer do
  is make the user approve one thing while it types another: the Guard derives the
  read-back and `values_hash` itself (signed skill + values it decrypts) and refuses to
  mint when the executor's hash differs (`guard.mismatch`, run stopped).
- Session JWT in `sessionStorage`; move to passkey-bound, httpOnly cookies with WebAuthn.
- Confusables table is a subset of Unicode TR39.
