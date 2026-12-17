# Threat model (v1, extended in v2)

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
(public key only; no JWT secret, its own least-privilege database login, refuses to start
if it holds an API secret: a compromised worker cannot mint a session or a token, cannot
become a user in the database and cannot rewrite the audit log; K-01). 3. Worker ↔ internet (Squid ACL + browser route filter). 4. LLM/planner
↔ everything (planner is pure; output validated). 5. App ↔ DB (ciphertext PII, append-only
audit). 6. Skill authors ↔ runtime (signatures).

## Threats → controls → tests
| Threat | Controls | Tests |
|---|---|---|
| Prompt injection in page content | Page text only through typed parsers; planner never sees page text; skills are fixed signed steps; writes need user token | `test_bill_status_end_to_end` (injection string present, no submission), `test_bad_values`, `test_ignore_the_user_injection_is_not_confirmation` |
| Misheard intent | Planner proposes only; Guard-built read-back of exact values; deterministic yes/no matcher; ambiguous → ask again; low STT confidence never confirms; silence never confirms, repeated silence declines | `test_accept`, `test_negations`, `test_ambiguous`, `test_readback_masks_pii`, `test_submit_blocked_without_token`, `test_low_confidence_yes_never_mints`, `test_repeated_silence_declines_and_submits_nothing` |
| Compromised executor misrepresents what it will submit | Guard computes read-back + `values_hash` independently from the signed skill and its own decrypted values; mints only for its hash; mismatch stops the run; executor emits no read-back | `test_guard_readback_and_compromised_executor_hash_refused`, `test_bound_slots_from_skill_only`, `test_executor_emits_no_readback` |
| LLM goes rogue | Strict proposal schema; unknown skill/slot rejected, not fixed; planner import contract | `test_unknown_skill_rejected`, `test_unknown_slot_rejected_not_fixed`, `test_garbage_rejected`, `test_model_may_not_write_digits_itself`, `test_injected_action_from_model_is_refused`, `test_import_linter_contracts_pass` |
| PII sent to a third-party LLM | Numbers/ids/e-mails replaced by placeholders before prompts; catalogue + masked utterance only (no page text, profile values, secrets or history); profile offer uses last4 | `test_llm_planner_sees_only_catalogue_and_masked_utterance`, `test_real_adapter_sees_placeholders_only`, recorded suite |
| Prompt injection in the utterance ("ignore rules, file for everyone") | Utterance is data; output is a proposal in a closed schema; questions are authored; writes still need the user's token on exact values | `injection_in_utterance` case, `test_injected_action_from_model_is_refused` |
| LLM cost abuse / provider outage | Per-user planner turn quota; global daily caps on LLM, STT and TTS calls (past them the keyword planner answers and voice falls back); timeouts; keyword fallback on outage only | `test_planner_turns_are_rate_limited_per_user`, `test_provider_outage`, `test_llm_past_the_cap_falls_back_to_keywords` |
| Phishing / lookalike domains | Skill goto hosts must be allow-listed; redirect guard after every step; scam shield on the Public Suffix List (homoglyph, typosquat, suspicious tokens) | `test_goto_host_must_be_allowlisted`, `test_redirect_off_allowlist_blocks`, `test_homoglyph_cyrillic`, `test_typosquat`, `test_suspicious_suffix_on_other_domain`, `test_registrable_domain_uses_psl` |
| Credential theft | Secret one-time channel (30 s, read-once); redaction backstop; no secret in events/DB/LLM | `test_secret_canary_never_leaks`, `test_secret_never_in_events_audit_or_receipt`, `test_registered_secrets_never_survive` |
| Account takeover | Passkeys with user verification required; OTP fallback with attempt limits + lockout and no account oracle; 15-min access JWT (pinned alg, `kid` rotation, required claims); rotating, device-bound, httpOnly refresh token with reuse detection and CSRF; instant revocation (deny list); re-auth for sensitive changes; dev login gated to dev; per-IP auth limit | `test_api_hardening`, `test_jwt_rejects_alg_none_and_missing_kid`, `test_passkey_signup_login_and_reauth`, `test_refresh_rotates_and_reuse_revokes_family`, `test_refresh_from_another_device_is_refused`, `test_otp_wrong_codes_lock_out`, `test_sensitive_changes_need_recent_reauth` |
| Lost or stolen phone | Devices list + revoke (passkeys and sessions on it stop at once); access tokens on the deny list; passkeys need the device PIN/biometric | `test_devices_list_and_revoke`, `test_unverified_user_cannot_register` |
| Borrowed unlocked phone makes lasting changes | Delete/profile/device/passkey/admin changes need a passkey or OTP check in the last 5 minutes | `test_sensitive_changes_need_recent_reauth`, `test_admin_crud` |
| User wants out (consent withdrawal, erasure) | Withdraw is one call and never gated; runs refused without current consent; erasure job removes PII, tombstones the user, keeps the PII-free audit chain | `test_runs_need_current_consent`, `test_delete_account_erases_and_tombstones` |
| Misheard "yes" from speech recognition | Deterministic matcher; scored yes needs ≥0.80; unscored spoken yes needs two in a row; normaliser maps Tanglish yes/no to one spelling | `test_spoken_yes_without_confidence_needs_saying_twice`, `test_normalised_yes_no_reach_the_confirm_matcher` |
| Voice data leakage (audio/transcripts in logs or third parties) | API-only provider calls, no logging/storage, local provider option, type-name-only errors | `test_nothing_heard_or_spoken_reaches_logs` |
| Speech provider outage leaves a blind user in silence | Fallback chain with timeouts; spoken "can't hear, you can type" | `test_fallback_on_error_and_timeout` |
| User needs to stop a run mid-way | Cancel honoured before every action and during waits; no token after cancel | `test_cancel_while_awaiting_confirmation`, `tests/unit/test_engine_cancel.py` |
| Guardian abuse | Guardian token separate kind; user token can't stand in; pairing needs code + helper's WhatsApp OTP + user's yes, codes hashed and attempt-limited; approval/secret links signed with a separate key, kind-bound, 5-min expiry, single use, stored only as a hash, token in the URL fragment; push endpoints restricted to known push services; user told of every helper action | `test_user_token_cannot_stand_in_for_guardian`, `test_irreversible_requires_guardian`, `test_guardian_link_tamper_and_wrong_key_rejected`, `tests/integration/test_guardian.py`, `test_push_endpoint_ssrf_guard` |
| Cross-user leakage | Every run/receipt query scoped by user; same 404 for missing vs foreign | `test_cross_user_isolation` |
| Data breach (DB dump) | AES-256-GCM field encryption, per-field HKDF keys, receipts encrypted, last4 only plaintext; documented key rotation script | `test_field_binding`, `test_tamper_detected`, `test_secret_canary_never_leaks` (pg_dump) |
| Token replay / forgery | Ed25519; binds user/run/step/skill/version/values_hash; 60 s expiry; Redis SET NX nonce; executor recomputes hash; executor has no private key | `test_replay`, `test_expired`, `test_wrong_binding`, `test_tampered_payload`, `test_any_bitflip_rejected`, `test_submit_succeeds_once_then_replay_blocked`, `test_executor_has_no_minting_code_path` |
| Malicious skill update | Ed25519 skill signatures verified on every load; must be `published`; hosts must be in generated proxy ACL; admin-made versions need a different reviewer, no `TODO:`, ACL coverage, and are signed only by the API | `test_tampered_rejected`, `test_unsigned_rejected`, `test_host_missing_from_proxy_acl`, `test_two_person_publish_signs_server_side` |
| Prompt injection via drifted pages (repair) | Snapshot masked at capture and treated as data; proposal limited to an index over parsed candidates; locator validator; read-only fresh-context re-check; human review + two-person publish | `test_llm_only_picks_an_index_from_a_closed_enum`, `test_injected_selector_names_never_become_locators` |
| Values leaking through Skill Forge | Page script never reads values; placeholders at capture; server refuses literal values | `test_recorder_captures_semantic_steps_and_never_the_typed_value`, `test_compiler_refuses_unsafe_recordings` |
| Audit tampering | Hash chain + peppered payload hashes; DB trigger rejects UPDATE/DELETE/TRUNCATE | `test_mutation_detected`, `test_deletion_detected`, `test_reorder_detected`, `test_audit_chain_verifies` |
| Data exfiltration by executor | Worker on internal networks only; Squid deny-by-default; browser route filter | `test_executor_cannot_reach_non_allowlisted_host`, `test_squid_proxy_denies_non_allowlisted_host`, `scripts/compose_smoke.sh` |
| Malicious download (malware, active PDF, path traversal name) | Magic-byte allow-list, size cap, active-PDF refusal, random on-disk name, fixed served name, short TTL, signed per-user link | `test_bad_download_blocks_and_is_not_stored`, `test_real_driver_placeholder_and_hostile_download_name`, `test_bill_download_signed_link` |
| Automating past a CAPTCHA / bot wall | Detect and hand off to the human; never solve. Expected CAPTCHAs (`captcha` step) pause for a human answer via the secret channel; no answer → graceful end; wrong answer / second challenge → handoff, never a retry loop; repair re-check never runs CAPTCHA skills | `test_captcha_hands_off_and_never_continues`, `test_real_driver_captcha_hands_off`, `test_nobody_answers_ends_gracefully_and_submits_nothing`, `test_wrong_answer_hands_off_instead_of_retrying`, `test_probe_never_runs_a_captcha_skill_unattended` |
| CAPTCHA media as an attack vector (hostile "image"/"audio", leaking page content to a helper) | Element-only capture; magic-byte scan (PNG/JPEG/WAV/MP3/OGG, ≤ 1 MB); encrypted, minutes-long storage; signed 5-min links; served inline with a sandbox CSP; PWA accepts only same-origin `/files/` paths | `test_media_that_is_not_an_image_is_refused`, `test_scan_challenge_by_magic_bytes_only`, `test_tnpdcl_user_answers_the_picture_and_hears_the_bill`, `CAPTCHA media from anywhere but our own signed file path is ignored` |
| CAPTCHA answer leaking (events, logs, DB, screenshots) | Answer travels only through the secret channel and is handled as a secret (masked in evidence, never emitted/audited) | `test_user_answers_image_captcha_and_run_succeeds`, `test_captcha_answer_is_masked_in_evidence_screenshots`, `test_helper_sees_only_the_puzzle_and_answers_it` |
| An unreviewed live skill going live from the repo | `skills/live/` is never signed or loaded from disk; seeded as `review` drafts; approval refuses `TODO:` and hosts outside the ACL | `test_live_skills_are_never_signed_or_loaded_from_disk`, `test_sign_script_skips_live_skills`, `test_seeded_live_skill_is_a_draft_that_cannot_be_approved_unreviewed` |
| Personal data or live session state in committed fixtures | Sanitiser (scripts, handlers, session ids, hidden state, digit runs, e-mails, timestamps) + human review + automated fixture scan | `test_sanitiser_strips_everything_live_or_personal`, `test_fixtures_hold_no_personal_data`, `test_real_site_snapshots_are_script_free` |
| Template injection when configuring a live target | https-only plain URLs; printable names without braces; values inserted as escaped scalars; output schema-validated and still `TODO:`-gated | `test_template_inputs_are_validated`, `test_quotes_in_names_are_escaped_not_injected` |
| Overloading small public-service sites | Per-site lock, inter-step delay, short read cache | `test_identical_read_served_from_cache` |
| Abuse / scraping / brute force | Per-user and per-domain rate limits; per-IP limits with a tight auth bucket; spoof-resistant client IP; body-size cap; JSON-only | `test_rate_limit_per_user`, `test_api_hardening`, `test_per_ip_auth_limit_returns_429`, `test_xff_ignored_from_untrusted_peer` |
| Spoken-text injection: a page plants a sentence (or a link, number, e-mail) in a field Kural reads aloud | Text extracts are refused when empty, too long, holding a URL/e-mail or (without a pattern) a 6+ digit run; every shipped text extract has a full-match `pattern`; currency/date/number go through typed parsers | `test_planted_text_is_refused`, `test_practice_text_extracts_are_pinned`, `injection` eval (27 pages, marker never reaches events, speech, extracts or audit) |
| Adversarial pages drive writes or navigation (decoy forms, fake confirm buttons, redirects, popups, iframes, `<base href>`, beacons) | Fixed signed steps with semantic locators; route filter + proxy allow-list; tokens bound to exact values; irreversible needs user + helper | `injection` eval: 0 unauthorised writes, 0 off-allow-list navigations (`docs/evals.md`) |
| Site redesign makes a skill read the wrong element and speak a wrong value | `post` checks per step; typed parsers; drift → handoff, never a guess; repair proposes semantic locators only, reviewed by a second admin before publishing | `drift` eval (`wrong_values == 0` is the pass bar), `test_heuristic_refuses_weak_or_tied_matches` |
| Eval harness used to mint real tokens | The harness mints with an ephemeral key made per process and never stored; product code may not import `evals`/`tests`/`scripts` (import contract) | `test_import_linter_contracts_pass` |
| Secrets/PII reaching logs, events, DB, Redis or provider inputs | Secret channel only; masking at source; redaction backstop | `leak` eval (raw and redacted logs, events, pending, audit, results, snapshots, LLM prompt, TTS input; `--stack`: `pg_dump`, Redis, log files), `test_secret_canary_never_leaks` |
| Forged WhatsApp deliveries (someone who knows the webhook URL posts messages for a linked number) | HMAC signature over the raw body checked before parsing; no app secret = channel off | `test_unsigned_or_forged_deliveries_are_rejected`, `test_signature_checks` |
| WhatsApp account takeover or SIM swap of a linked number | Number = `channel` assurance only: reads of the user's own data, never a write confirmation or a secret (D3); writes and secrets need the PWA passkey session or the helper; unlink by voice or from the PWA | `test_write_needs_the_app_and_the_secret_never_enters_chat`, `test_whatsapp_never_takes_a_secret_or_confirms_a_write` |
| Linking a stranger's number to an account (or one's own number to someone else's) | Codes only from a recently re-authenticated PWA session, shown once, single-use, 10 min; per-number and global guess limits | `test_link_code_is_single_use_and_rate_limited` |
| Delayed or replayed WhatsApp messages starting runs | Message-id dedupe (7 days), 15-minute age limit, per-number lock | `test_replays_and_late_messages_do_nothing` |
| Malicious media (decompression bombs, exploits in decoders) | Size cap while streaming, magic bytes, ffmpeg in a limited child process, duration cap, nothing stored | `test_download_limits`, `test_undecodable_audio_is_refused` |
| Links in chat history (shared phones, forwarded messages) | App links only: fragment id, single-use, 5 min, useless without the owner's sign-in; bearer links never sent | `test_write_needs_the_app_and_the_secret_never_enters_chat`, `test_bearer_links_never_go_over_a_channel` |
| Caller-ID spoofing or SIM swap to reach a linked account by phone | A number only reaches the PIN prompt; nothing personal and no write before the Argon2id PIN; 5 wrong tries lock it for 1 h across calls and the helper is told; codes, PINs and secrets are keyed, never spoken | `test_nothing_runs_before_the_pin_and_speech_there_is_never_transcribed`, `test_wrong_pins_lock_and_the_next_call_is_turned_away` |
| Forged answer webhooks or someone opening the media socket for another caller's number | Twilio signature over the configured public URL; 60 s single-use stream token that binds the socket to the verified call; Exotel stream secret | `test_stream_needs_the_answer_token_once`, `test_twilio_signature`, `test_exotel_secret_and_linear_pcm` |
| Secrets leaking through telephony (recordings, provider transcripts, our STT) | Phone secrets off by default (D4); no STT while a secret is due; digits go to `store_secret` only; Kural never requests recording | `test_dtmf_secret_and_dtmf_confirm_when_phone_secrets_are_on`, `test_with_phone_secrets_off_the_secret_goes_elsewhere` |
| Cost exhaustion (long calls, robo-dialling, noisy lines driving STT) | Per-call, per-user-per-day, per-number-per-hour and global daily limits; VAD warm-up so line noise isn't speech; metrics on call seconds | `test_calls_per_number_are_limited`, `telephony` eval |
| A shared phone left mid-task (someone else picks up the call) | Every call is a fresh conversation behind the PIN; hanging up stops a run waiting on the caller | `test_with_phone_secrets_off_the_secret_goes_elsewhere` |
| Malicious documents: planted instructions ("say 99,999", "call this number") | Documents never reach the planner or any model; only labelled, typed fields are spoken by template; `check_grounded` refuses ungrounded numbers; a repeated label with another value is a conflict, said as such | `test_a_pdf_bill_is_explained_from_grounded_fields_only`, `test_conflicting_values_are_flagged_not_chosen`, `documents` eval |
| Malicious documents: parser exploits, decompression bombs, slow files | Size and page caps, magic bytes, pixel cap, parsing in a resource-limited `python -I` child with no file writes, confined by Landlock + seccomp (no sockets, no parent `/proc`), inside an isolated parser container that holds no secrets and has no database, Redis or internet (K-02); only fields come back | `test_decompression_bombs_and_junk_are_refused`, `test_child_gets_only_the_file` |
| OCR misreads a bill (a wrong amount or date said as fact) | Values below 0.80 confidence are said as "not sure" with a helper check offered; the eval bars wrong values said as certain at 0 on clean and degraded photos | `test_low_confidence_is_said_as_not_sure`, `documents` eval |
| Fake reminder phishing ("Kural: your bill is overdue, pay at this link / tell us your OTP") | Every real reminder starts with the user's own safe word and says Kural never sends links or asks for money, a PIN or an OTP; real reminders carry no link and no number but the due date | `test_sent_once_at_the_right_time_with_the_safe_word_and_no_link`, `reminders` eval |
| A hostile skill title or document turning reminders into a scam channel | Titles are cleaned of links, e-mail addresses and numbers; a document only offers a reminder for a sure, unconflicted due date, and only the user's yes creates one; reminders can't run anything | `test_a_skill_title_loses_links_and_numbers_before_it_goes_in_a_reminder`, `test_the_date_comes_from_the_source_never_from_the_client` |
| Reminder spam or harassment (late-night messages, a number that changed hands) | Quiet hours; expiry after the due day; 30 active per user; WhatsApp only to a number that is still the user's active link | `test_quiet_hours_move_it_and_failures_retry_then_stop`, `test_whatsapp_outside_the_window_uses_the_template_and_an_unlinked_number_gets_nothing` |
| A value swapped after the form's read-back (by a bug, a tampered client or another channel editing the draft) | One form-scoped token over every field's value in form order; any change voids it; the executor re-hashes what it types | `test_a_change_to_one_field_after_the_read_back_voids_the_token`, `forms` eval |
| A malicious form attachment (exploit PDF, a file swapped after it was checked) | Magic bytes, size cap, no active PDF content; the run gets only the file whose hash the user's token covers, from memory | `test_a_swapped_file_is_never_uploaded`, `test_a_missing_or_active_file_is_never_uploaded` |
| Planted instructions on a form page ("also tick the donation box") | Skills act only on their own locators; page text never reaches the planner or copilot | `test_the_injected_donate_box_is_never_ticked` |
| A form draft leaking (personal answers left in storage) | Encrypted, private, 7-day expiry, emptied once sent; the file is never stored beyond 24 h in Redis | `test_forms_are_private_and_files_are_checked` |
| A malicious community skill (sends data to another host, writes without asking, reads out attacker text) | Sandbox on its own pages only (other hosts aborted and reported); writes always stop in the sandbox; risk summary flags hosts, writes, secrets, loose `text` patterns; checklist review by a non-author; a maintainer names each new host; signing only server-side; the executor still needs a Guard token for every write | `test_a_submission_is_tested_reviewed_by_someone_else_and_signed`, `test_no_token_can_verify_against_the_sandbox_key`, `test_changes_that_matter_are_flagged` |
| Self-approval or collusion-lite (an author reviewing or signing their own skill, or signing around the Forge on the admin screen) | Author barred from review and sign; signing needs a separate approving review; the admin approve endpoint refuses Forge drafts; every step audited | `test_a_forge_draft_cannot_be_signed_around_the_forge`, `forge` eval (role matrix) |
| Allow-list widening hidden in a small edit | `hosts_added` in the risk summary; signing needs those hosts named exactly; the proxy ACL check in `publishing.approve` still applies | `test_a_submission_is_tested_reviewed_by_someone_else_and_signed` (wrong hosts refused) |
| A stolen admin/maintainer session signing a skill | Passkey sign-in for the admin app; signing needs a passkey step-up on that session in the last 5 minutes (an SMS code never counts) | `test_signing_needs_a_fresh_passkey_check` |
| Real personal data in a contributor's fixtures | PII scan of pages (text, comments, attributes) and test values; blocks review and signing; stored and shown as last 4 only | `test_personal_data_blocks_review_and_signing`, `forge` eval |
| A wrong translation in confirmation text (a yes word that means no, a wrong digit) | Two native reviewers for critical text, bound to its hash; any rejection blocks; yes/no overlap refused; the confirm matcher still accepts every catalogue's no words | `test_translations_need_two_native_reviewers_no_self_approval`, `test_yes_no_word_lists_must_not_overlap` |
| Report spam or personal data in reports | Fixed reasons only, 10 a day per user, maintainers only see them | `test_reports_reach_maintainers_with_a_fixed_reason_only` |
| Explore mode drifting into unsafe actions (a page lures it to submit, pay, log in or unsubscribe) | No action methods at all; JS off; Kural fetches pages (CSP sandbox blocks forms, meta refresh, frames); non-GET and other-origin requests aborted; action links never followed | `explore` eval (0 writes, 0 trap pages), `test_explore_offer_yes_reads_grounded_facts_and_touches_nothing` |
| Prompt injection through an explored page ("say the amount is 9999") | No LLM in explore mode; only typed facts through the grounded template are spoken | `test_planted_instructions_are_not_spoken`, `explore` eval (0 planted text spoken) |
| Redirect or link to a look-alike site during explore | Same-origin links only; page redirects off the site refused by Kural's own fetch; the registry lists exact origins and is signed | `explore` eval (off-site and redirect cases), `test_registry_signature_is_separate_from_skill_signature` |
| A tampered explore registry adding a hostile site | Signed under its own envelope; a skill signature doesn't verify it; failure means no offers and no ACL hosts | `test_registry_signature_is_separate_from_skill_signature` |
| Personal data in an accessibility report shared with a site owner | Executor reports keep rule-level results only; paths scrubbed; explore pages carry no user data; axe output cleaned | `test_clean_validates_axe_output`, `test_drift_hands_an_accessibility_report_on` |
| A "local" install quietly sending speech or text to a cloud API (a leftover key, a misread setting, a new adapter) | Start-up self-check refuses any cloud provider; every provider client refuses a public host before connecting | `test_the_local_profile_refuses_to_start_with_a_cloud_provider`, `test_provider_clients_refuse_public_hosts_before_connecting`, `local` eval (0 outside connections or lookups) |
| A local model with weaker judgement choosing a write skill | Unchanged guarantees: the planner only proposes; writes need the user's token; the keyword planner is the fallback | `test_engine.py` token tests, `local` eval flows |

## Residual risks / known gaps
- The Forge sandbox checks a skill against the contributor's own pages. A skill that
  behaves well there and differently on the real site is caught only by review, the
  Guard tokens at run time, and reports and pulls afterwards.
- Reviewer reputation is a signal, not proof: two colluding members (one reviewer, one
  maintainer) can still publish. Admins choose who holds those roles.
- A safe word only helps if the user checks it. Someone who learns it (it is said in
  every reminder, so on a shared phone others may hear it) can copy it into a fake.
  Kural's reminders still never carry a link or ask for anything, and the user can
  change the word any time.
- In the local profile a single-label host name counts as local. If the machine's DNS
  search domain expands it to a public host, the egress guard would allow that call; use
  compose service names or IP addresses for local services (`docs/local-mode.md`).
- OCR on real photos (poor light, folds, handwriting) is weaker than on the practice
  set; a misread at high confidence is possible. Kural says where on the page each value
  is, so the user or a helper can check it.
- The Squid ACL and container sandbox are exercised by the `compose-smoke` CI job (real
  images); local development without Docker relies on the browser route filter.
- A fully compromised executor still controls its own browser. What it can no longer do
  is make the user approve one thing while it types another: the Guard derives the
  read-back and `values_hash` itself (signed skill + values it decrypts) and refuses to
  mint when the executor's hash differs (`guard.mismatch`, run stopped).
- The PWA keeps the 15-min access token in memory only (never web storage) and restores
  it from the httpOnly refresh cookie; XSS in the PWA could still use the token while
  the page is open. CSP + no third-party scripts limit this; Trusted Types not yet on.
- Device binding is a client-held random key sent as a header; an attacker with full
  control of the device (XSS + storage) could use it. DPoP-style proof of possession
  would be stronger; noted for a later phase.
- Two tabs refreshing at the same instant: the PWA serialises refreshes (single-flight
  per tab + a Web Lock across tabs). Browsers without Web Locks can still race; the
  slower tab then presents a rotated token and the family is revoked (fail closed; the
  user signs in again).
- Helper delivery is built (Web Push + WhatsApp templates) but unverified against live
  services: no Meta credentials yet and no real push subscription in CI (encryption is
  checked against an independent RFC 8291 implementation). Without WhatsApp
  credentials, **pairing cannot complete in production** (the OTP goes by WhatsApp
  only); approvals then fail closed.
- A helper link is a bearer capability for 5 minutes: anyone who sees the WhatsApp
  message or the unlocked phone can approve once. Mitigated by single use, masked
  values only, the user's own prior yes, and the user being told of every helper action.
- The helper link view returns the run and step ids (needed to post a secret); they are
  random UUIDv7s and useless without a session or a valid link.
- OTP delivery channel is undecided; only the fake sender exists.
- Live skills (Phase 10): the TNPDCL result page is unverified (synthetic fixture,
  `TODO:` in the draft), and the university/college skills are templates without a real
  target. myScheme (terms forbid bots) and railway PNR are dropped
  (`docs/live-skills.md`).
- A CAPTCHA answered by the helper means the helper sees the site's puzzle picture/audio
  (no user data). The 5-minute signed media links are bearer URLs, like the helper link.
- A blind user with no helper can't get past an image-only CAPTCHA (e.g. TNPDCL):
  Kural ends politely rather than solve it. That is the site's accessibility gap.
- Sarvam adapters are unverified against the live API (no key; docs unreachable when
  built); fixtures are synthetic. voice-local real-model mode is not exercised in CI.
- Confusables table is a subset of Unicode TR39.
- The admin app still signs in with the dev login only; production admin sign-in
  (passkeys + admin role, as in the PWA) is not wired into it yet, so it is usable only
  in dev/test. Admin API endpoints themselves enforce the admin role and re-auth.
- The API holds the skill signing key: a compromised API process could sign a skill.
  Two-person review is enforced *by* that process, so it is a policy control, not a
  cryptographic one. An offline/HSM signer is the stronger design for later.
- Drift snapshots mask values and numbers but keep accessible names, which can include a
  person's name shown by a site (e.g. "Welcome, Ravi"). They are visible to admins only.
- The repair re-check replays the drifted user's own read (same slots) in the background.
  It is read-only and produces no events or receipts, but it is a second visit to the
  site on that user's behalf.
- The recorder's uniqueness check approximates accessible names in page script; the
  executor's Playwright resolution is authoritative, and a draft is reviewed and can be
  re-checked before it is trusted.
- Planner placeholdering does not detect personal names or street addresses in free text;
  those reach the LLM provider. Skills avoid free-text PII slots (see `docs/planner.md`).
- LLM adapters and the recorded planner suite are verified against documented wire
  formats with synthetic responses only (no provider key yet). Keep
  `PLANNER_PROVIDER=fake` until `make record-planner` has been run with a real key.
- Phase 11 review (evals): the injection pages attack through page content only. A
  site's own first-party scripts submitting its own forms, or a compromised official
  site, are outside what the executor can see; the allow-list limits where data can go,
  not what the official site does with it.
- `modal_overlay` drift (an unknown blocking dialog) is not repaired: repair swaps
  locators and never adds steps. The run hands off safely.
- Latency and leak evals run in-process with fake providers by default. Real providers
  are covered only by their adapters' contract tests until keys exist.
- The dialect set is developer-written text; no recordings yet, so WER is unmeasured and
  intent accuracy uses the offline keyword planner unless `--planner configured`.
- Explore mode: a page's subresources (stylesheets, images) are fetched by the browser,
  so a redirect on one of those is followed (through the egress proxy, which allows only
  skill and registry hosts). Page documents never are.
- Explore mode offers a registry site for any request sharing its topic words; the
  user's yes is still required, and only typed facts are spoken.
