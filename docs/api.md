# API (v1)

The typed TS client is generated from the OpenAPI schema (`make gen-types` →
`apps/*/src/generated/api.ts`; operation names = route function names). `/docs` and
`/openapi.json` are served only in dev/test.

## Sign-in

| Flow | Calls |
|---|---|
| New account (passkey) | `POST /auth/passkey/register/options {display_name}` → `navigator.credentials.create` → `POST /auth/passkey/register/verify` (header `X-Kural-Device`) |
| Login (passkey) | `POST /auth/passkey/login/options` → `navigator.credentials.get` (discoverable, no username) → `POST /auth/passkey/login/verify` |
| Login (OTP fallback) | `POST /auth/otp/request {phone}` (always 202) → `POST /auth/otp/verify {phone, code}` |
| Stay signed in | `POST /auth/refresh` with the `kural_rt` cookie, `X-CSRF-Token` = `kural_csrf` cookie, and `X-Kural-Device` |
| Sign out | `POST /auth/logout` |
| Re-auth (sensitive change) | `POST /auth/reauth/options` → `get()` → `POST /auth/reauth/verify`, or `POST /auth/reauth/otp {phone, code}` |

* **Access token**: 15-min JWT in `Authorization: Bearer`. Claims `sid` (session family,
  revocable at once) and `aat` (time of the last passkey/OTP check).
* **Refresh token**: httpOnly, `SameSite=Strict` cookie scoped to `AUTH_COOKIE_PATH`
  (`/api/auth` behind the PWA proxy); rotated on every refresh. Presenting an old one,
  or using it from another device, revokes the whole session family.
* **Device key**: random ≥128-bit value the client generates once and keeps; sent as
  `X-Kural-Device` at login and refresh. Only its hash is stored.
* A `401 {"detail": "reauth_required"}` means: run a re-auth flow, then retry with the
  new access token.

## Account (`/me`)

| Endpoint | Notes |
|---|---|
| `GET /me` | display name, language, admin flag, whether an OTP phone and current consent exist |
| `PUT /me/otp-phone` | re-auth; stores only an HMAC of the number |
| `GET /me/devices`, `POST /me/devices/{id}/revoke` | revoke needs re-auth; kills that device's passkeys and sessions |
| `GET /me/profile`, `PUT /me/profile/{field}`, `DELETE /me/profile/{field}` | values go in, only `last4` comes out; PUT needs re-auth |
| `GET/POST /me/consent`, `POST /me/consent/withdraw` | grant must name the current version; withdraw is never gated |
| `POST /me/delete {confirm: true}` | re-auth; withdraws consent, cancels runs, signs out everywhere, queues erasure |
| `GET /me/languages` | all five languages with `available` (ml/te/kn stay false until reviewed; see `docs/languages.md`) |
| `PUT /me/lang {lang}` | set the preferred language; `409` for a language that isn't reviewed |
| `GET /me/channels` | linked WhatsApp/phone numbers: id, channel, last 4 digits, linked time, method |
| `POST /me/channels/link-code {channel}` | recent re-auth; a 6-digit code to send from the number being linked (10 min, single-use); `429` after 10 an hour |
| `POST /me/channels/{id}/unlink` | revoke a link; `404` if not yours or already revoked |
| `POST /me/channels/continue {link}` | open the run an app link points to; owner only, single-use, 5 min; `404` otherwise |
| `GET /channels/whatsapp/webhook` | Meta's verify-token handshake (`hub.mode`, `hub.verify_token`, `hub.challenge`) |
| `POST /channels/whatsapp/webhook` | signed deliveries (`X-Hub-Signature-256`); `401` unsigned, `503` channel off; handled in the background |
| `POST /channels/phone/{provider}/webhook` | the provider's answer webhook (Twilio: signed form post; `fake`: JSON, dev/test only); answers with TwiML that opens the media stream with a 60 s single-use token; `401` bad signature, `404` provider not configured |
| `WS /channels/phone/{provider}/media` | the call's audio stream; closed (`1008`) without a valid stream token (Twilio, fake) or stream secret (Exotel) |
| `GET /me/phone-pin` | whether a phone PIN is set and whether it is locked |
| `PUT /me/phone-pin {pin}` | recent re-auth; sets (and unlocks) the PIN; `422` for weak PINs |

## Runs

`POST /runs` (returns `consent_required` without current consent), `GET /runs/{id}`,
`WS /runs/{id}/events`, `POST /runs/{id}/steps/{step}/confirm`,
`POST /runs/{id}/steps/{step}/secret` (bearer, or `X-Guardian-Link` from a helper's
secret link), `POST /runs/{id}/steps/{step}/secret/helper`, `POST /runs/{id}/cancel`.

CAPTCHA handoff (`docs/live-skills.md`):
- `captcha.required` events carry `data: {image?, audio?}`. Over the WebSocket these are
  5-minute signed links: `GET /files/{id}?u&exp&sig`, purpose `captcha`, served
  `inline` with `Content-Security-Policy: default-src 'none'; sandbox`.
- The answer goes to `POST /runs/{id}/steps/{step}/secret`, like any secret.
- `POST …/secret/helper` works for a CAPTCHA step too. The helper's
  `POST /helper/links/view` then returns `challenge: {image?, audio?}` as the same kind of
  signed links (picture and audio only, nothing personal).

## Receipts and files

| Endpoint | Notes |
|---|---|
| `GET /receipts` | the user's latest 50 receipts (decrypted; masked values only) |
| `GET /receipts/{run_id}/replay` | "what did you do?": the receipt's actions as plain bilingual sentences |
| `GET /files/{id}?u&exp&sig` | a download or CAPTCHA medium through a 5-minute signed link; `no-store`; files expire after 15 minutes |

## Voice — see `docs/voice.md`

| Endpoint | Notes |
|---|---|
| `WS /voice/stream` | bearer token in the subprotocol (`kural.bearer, <token>`), never the URL; binary audio frames in, transcripts/commands out; caps, quotas, 120 s idle timeout |
| `POST /voice/tts {text, lang, rate?, spell_out?}` | WAV, numbers rewritten for listening, 500-character cap, per-user quota, `no-store` |

## Documents — see `docs/document-reader.md`

| Endpoint | Notes |
|---|---|
| `POST /documents {content_b64, source: upload\|photo}` | a PDF or photo (≤ 5 MB, ≤ 10 pages, PDF/PNG/JPEG/WebP by magic bytes); parsed in a limited child process; returns the template explanation and grounded fields (ids masked to last 4). `422 {detail: <reason code>}` if refused, `413` over the body cap, `429` over 20 per hour |
| `POST /documents/from-run-file {file_id}` | the same for a file a skill run downloaded; owner only and before it expires, else `404` |
| `GET /documents` | summaries only (type, pages, dates), newest first |
| `GET /documents/{id}` | the explanation and fields again; another user's id is `404` |
| `DELETE /documents/{id}` | deletes the document and its facts (`204`) |

## Reminders — see `docs/reminders.md`

| Endpoint | Notes |
|---|---|
| `GET /reminders/offer?source_kind=run\|document&source_id=` | the question to ask ("… Shall I remind you 2 days before?") with the server-read due date; `404` when there's nothing to offer (no due date, unsure or conflicting, past, already agreed, or not yours) |
| `POST /reminders {source_kind, source_id, days_before?}` | create after the user's yes (no date field: `422` if one is sent). `409 no_safe_word` / `no_address`, `422 too_late`, `429 too_many` (30 active) |
| `GET /reminders` | the user's reminders (not cancelled), with status and next send time |
| `DELETE /reminders/{id}` | cancel one (`204`; another user's is `404`) |
| `POST /reminders/stop-all` | cancel all; `{cancelled: n}` |
| `GET /reminders/settings` | channel, quiet hours, weekly list, and whether a safe word, push and WhatsApp are set (never the word or the number) |
| `PUT /reminders/settings {channel, quiet_start, quiet_end, weekly_digest}` | quiet hours as `HH:MM` IST |
| `PUT /reminders/safe-word {word}` | needs a fresh passkey/OTP check; 1–3 words of letters, else `422` |
| `PUT /reminders/push {subscription}`, `DELETE /reminders/push` | web push on or off for this phone; only known push services, else `422` |

## Forms — see `docs/form-copilot.md`

| Endpoint | Notes |
|---|---|
| `POST /forms {skill_id, lang}` | start a form skill, or carry on the user's open draft of it (a draft whose run failed or was declined is reopened for review). `404 no_such_form`, `403` without consent, `429` over `FORMS_PER_HOUR` |
| `GET /forms` | the user's open drafts: title, answered / total, expiry |
| `GET /forms/{id}` | the form: sections, fields (labels, questions, `value_masked` as in the Guard's read-back), the current question or the review, and what to say. Another user's is `404` |
| `POST /forms/{id}/answer {value}` | a typed answer to the current question, checked by the signed skill's rules (always a value, never a command) |
| `POST /forms/{id}/say {value}` | a spoken or chat answer: "back", "skip", "change mobile number", "ready" apply |
| `POST /forms/{id}/back`, `/skip`, `/change {field}` | move between questions; skip only an optional field |
| `POST /forms/{id}/attach {content_b64}` | a file for the file field: PDF/PNG/JPEG by its bytes, 10 MB, no active PDF content (`422` reason code); kept encrypted in Redis for `FORM_ATTACHMENT_HOURS` |
| `POST /forms/{id}/submit` | every answer valid → a run is created (`{run_id, form}`). Nothing is sent until the Guard's whole-form read-back is confirmed (and the helper approves). `409 form_incomplete` / `file_missing` (that field is asked again), `409 form_submitted` |
| `DELETE /forms/{id}` | discard: the answers and the file go now (`204`) |

`POST /runs` answers `{status: "form", form_id, say}` when the planner picks a form
skill: the copilot asks every field (the planner's slot guesses are dropped).

## Other

| Endpoint | Notes |
|---|---|
| `POST /scam-check {url}` | lookalike-domain check against a built-in list of official domains (`kural/guard/scam_shield.py`); returns a verdict, reasons and a bilingual warning (signed in) |
| `GET /healthz` | liveness: always `{status: ok}` |
| `GET /readyz` | readiness: `{"ready": true}` with `200`, or `{"ready": false}` with `503`, and nothing else (K-16). The checks behind it are `db`, `redis`, `proxy`, `keys_loaded` and `skills_verified` (every published skill re-verified against its signature and the proxy ACL; the answer is remembered for 30 s). Limited to 120 calls a minute per client, like any other route |
| `GET /admin/health` | admin only: the same verdict with the detail: each of those checks, `features` (`whatsapp`, `phone`, `ocr`: on/off only, never gating), `profile` (`cloud`/`local`) and `providers` (`kind:name:cloud\|local`, no hosts or keys) |
| `GET /metrics` | Prometheus counters (no personal data). With `METRICS_TOKEN` set, needs `Authorization: Bearer <token>`; with none set it is served in development only and is a `404` elsewhere |
| `POST /auth/dev-login` | dev/test only (`404` in prod); its tokens can't be refreshed and are refused outside dev |
| `POST /dev/channels/{whatsapp,phone}/link {ref}` | dev/test only: link a fake channel address to the signed-in user (stands in for the Phase 3 link-code flow) |
| `POST /dev/channels/{whatsapp,phone}/message {ref, kind, text?, button?, dtmf?, confidence?, language?, assurance}` | dev/test only: one inbound message through `conversation.session`; returns what the fake channel sent |
| `POST /dev/channels/{whatsapp,phone}/sync {ref, assurance}` | dev/test only: say any new run events on the fake channel (see `docs/channels.md`) |

## Helper (guardian) — see `docs/guardian.md`

| Side | Endpoint | Notes |
|---|---|---|
| user | `GET /guardians`, `GET /guardians/activity` | status, last 4 of the helper's number, the yes/no question once verified |
| user | `POST /guardians/pair {helper_contact}` | re-auth; returns the 6-digit code to read out |
| user | `POST /guardians/{id}/confirm`, `POST /guardians/{id}/revoke` | `{utterance, spoken, confidence?}`, deterministic yes/no |
| helper | `GET /helper/vapid` | Web Push public key |
| helper | `POST /helper/pair/start {phone, code}` → `202 {ticket}`; `POST /helper/pair/verify {ticket, otp, push?}` | no account |
| helper | `POST /helper/links/view {token, kind}`, `POST /helper/links/decide {token, decision}` | signed single-use link token in the body; every failure is `400 not possible` |
| dev | `GET /dev/guardian/outbox` | dev/test + fake notifier only |

## Forge community — see `docs/forge-community.md`

Roles are read from the database per request; ✱ = needs a recent re-auth
(`401 reauth_required`), ✦ = needs a passkey step-up in the last 5 minutes
(`401 stepup_required`). Rule refusals are `409 {detail}` (429 for rate limits).

| Who | Endpoint | Notes |
|---|---|---|
| any member | `GET /forge/me` | handle, roles, review languages, reputation |
| admin | `GET /forge/members`; `PUT /forge/members/{user_id}` ✱ `{handle, roles[], languages[]}` | an empty `roles` removes the member's roles |
| contributor | `GET /forge/me/hours.csv` | confirmed minutes only |
| contributor | `POST /forge/submissions` ✱ `{yaml, fixtures[{method, path, html}], test_inputs{slots, secrets}, note, minutes}` | 10/day; PII scan → `pii_found`, else `testing` and the sandbox job |
| contributor (own) / reviewer | `GET /forge/submissions`, `GET /forge/submissions/{id}` | contributors see only their own (others are 404); detail has YAML, diff, risk, PII findings (last 4), sandbox report, test value **names** only |
| contributor (own) / reviewer | `GET /forge/submissions/{id}/fixtures/{n}` | `text/plain`, `nosniff`, `CSP: sandbox` — never rendered |
| author | `POST /forge/submissions/{id}/withdraw` ✱ | |
| reviewer (not the author) | `POST /forge/submissions/{id}/reviews` ✱ `{verdict, checklist, minutes_confirmed, note}` | approve needs every checklist item |
| maintainer (not the author) | `POST /forge/submissions/{id}/sign` ✦ `{approve_hosts[]}` | needs an approval by a non-author, a clean scan, a passing sandbox run and exactly the added hosts; signs via `kural.skills.publishing` |
| maintainer | `POST /forge/skills/{id}/pull` ✱ `{reason}` | retires every published version |
| any user | `POST /skills/{id}/report` `{reason, skill_version?}` → 202 | fixed reasons only; 10/day |
| maintainer | `GET /forge/reports`; `POST /forge/reports/{id}/resolve` ✱ `{resolution}` | |
| reviewer (with the language) | `GET /forge/translations/{lang}`; `POST /forge/translations/{lang}/reviews` ✱ `{entry, text_sha, verdict, text?}` | approvals bound to the text's SHA-256 |
| maintainer | `GET /forge/translations/{lang}/export` | applied by `scripts/apply_translation_reviews.py` |

Admin sign-in uses the same passkey endpoints as the PWA (`/auth/passkey/login/*`,
`/auth/reauth/*`); a passkey re-auth also opens the signing step-up window.

## Explore mode — see `docs/explore-mode.md`

There is no explore endpoint for users: the offer comes back from `POST /runs` as
`{status: needs_input, expect: "explore_offer", dialog_id, say}` when no skill matches
and a registry site does; answering yes with the same `dialog_id` returns
`{status: started, run_id}`. The run (`skill_id: "_explore"`) is followed like any
other (`GET /runs/{id}`, `WS /runs/{id}/events`, `POST /runs/{id}/cancel`).

| Who | Endpoint | Notes |
|---|---|---|
| admin | `GET /admin/explore/runs?limit=` | site, registry topic words, pages read, facts (ids as last 4), refused count; no user |
| admin | `GET /admin/explore/runs/{id}/draft` → `{yaml}` | only for a run that found something and a site still in the registry; finish it and submit through the Forge |

## Accessibility reports — see `docs/a11y-reports.md`

| Who | Endpoint | Notes |
|---|---|---|
| admin | `GET /admin/a11y-reports?host=&limit=` | host, scrubbed path, trigger (`drift`, `captcha`, `explore`), issue count |
| admin | `GET /admin/a11y-reports/{id}` | violations (rule, impact, WCAG, help, count) and the Markdown report |
| admin | `GET /admin/a11y-reports/{id}/export?format=md\|html\|pdf` | a download (`Content-Disposition: attachment`, `nosniff`) |

## Admin (`/admin`, admin role; changes also need re-auth)

Skills (`GET /skills`, `GET /skills/{id}/{v}`, `POST /skills/{id}/{v}/retire`), repair
queue (`GET /repair-queue[/{id}]`, `POST /repair-queue/{id}/dismiss`), users
(`GET /users`, `PATCH /users/{id} {is_admin}`, `POST /users/{id}/sessions/revoke`),
`GET /runs`, `GET /audit`, `GET /audit/verify`, `GET /deletion-jobs`.

Publishing and repair (see `docs/skill-forge.md`): `POST /skills/drafts {yaml}`,
`GET /skills/{id}/{v}/review` (diff, ACL gaps, TODOs, author flag),
`POST /skills/{id}/{v}/approve` (different admin; signs server-side), `.../reject`;
`POST /forge/recordings {start_url, steps}`, `GET /forge/recordings`,
`POST /forge/recordings/{id}/compile {skill_id, title_en}` → `{yaml}`;
`POST /repair-queue/{id}/propose`, `.../accept` (→ draft); `GET /health/skills`,
`GET /evals`, `GET /acl`. Refusals of a rule come back as `409 {detail}` with a reason
an admin can act on; invalid YAML is `422`.
