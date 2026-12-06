# Helper (guardian)

A **helper** is someone the user trusts (a son, a neighbour) who must also approve every
**irreversible** step (payments) and can type a one-time secret (e.g. an OTP that went
to their phone) for the user. The helper has **no account**: they act only through
short-lived signed links. Code: `kural/guardian/*`, `kural/api/guardian_service.py`,
`kural/api/routers/guardian.py`, PWA `screens/Guardian.tsx` (user) and
`screens/Helper.tsx` (helper).

## Pairing (three proofs)

1. **User starts** (`POST /guardians/pair {helper_contact}`, needs a recent passkey/OTP
   check). Kural shows and speaks a **6-digit code** (stored HMAC-hashed, 15 min,
   `GUARDIAN_PAIR_TTL_S`). One helper per user.
2. **Helper proves the code and their phone**: on `/helper` they enter their number and
   the code the user read to them (`POST /helper/pair/start`; 5 wrong tries burn the
   code; unknown number and wrong code get the same answer). Kural sends a **WhatsApp
   OTP** to that number and returns a single-use ticket (Redis, 3 tries). The helper
   enters it (`POST /helper/pair/verify`), optionally with a Web Push subscription.
3. **User says yes**: the user's screen asks "add the person with the number ending
   0 0 0 1?" — answered by the deterministic matcher (`kural/guard/confirm.py`; a spoken
   yes needs STT confidence ≥ 0.8). Only then is the helper `active`.

The user can remove the helper at any time by saying yes to "Remove helper"
(`POST /guardians/{id}/revoke`): open links die at once and the helper is told.

## Approval links

When an irreversible step is confirmed by the user, the API (Guard) creates one
`guardian_requests` row per helper and sends a link
`{PUBLIC_APP_URL}/helper/approve#t=<token>`:

* Ed25519-signed with the **guardian-link key ring** (separate from confirmation tokens);
  claims run, guardian, kind (`approve` | `secret`), expiry ≤ **5 minutes**.
* The token is in the URL **fragment**, so it never reaches a server log or a Referer;
  the page reads it once and removes it from the address bar. Only its hash is stored.
* **Single use**: `UPDATE … WHERE status = 'pending'` — a second use, an expired or
  revoked link, or a link of the other kind gets the same `400 not possible`.
* The helper sees **only masked values** (skill title + `••••last4`). On approve, the
  Guard re-derives the values from the signed skill, checks their hash against the
  request, then mints the **guardian-kind** token bound to the same `values_hash`.
* No active helper → the step is declined at once. A failed send leaves the request to
  expire with the confirmation timeout (fail closed either way).
* The user is told about every helper action (`guardian.result` event, spoken).

## Secret-entry link

`POST /runs/{id}/steps/{step}/secret/helper` sends a `kind=secret` link
(`/helper/secret#t=…`). The helper's value goes through the **same** secret endpoint as
the user's, `POST /runs/{id}/steps/{step}/secret`, authenticated by the
`X-Guardian-Link` header instead of a bearer token; the link is bound to that run and
step and is consumed on use. The user hears "your helper typed it".

## Delivery

`GUARDIAN_NOTIFIER=fake` (dev/test only): messages stay in memory; signed-in dev users
can read them at `GET /dev/guardian/outbox` (404 otherwise) — used by E2E to play the
helper. Anywhere else: **Web Push first, WhatsApp as fallback**; pairing OTPs always go
by WhatsApp because they prove control of that number. A failed send never blocks: the
request just expires.

### Web Push (works without Meta)

RFC 8030 + RFC 8291 (`aes128gcm`) + RFC 8292 (VAPID ES256), implemented on
`cryptography` and checked against the independent `http-ece` package. Subscriptions
are attacker-controlled input: the endpoint must be `https`, port 443, no userinfo, on a
known push-service host (FCM, Mozilla, Windows, Apple); redirects are never followed.
TTL 300 s. Payload: title, masked summary, link. The service worker's `push-sw.js`
shows it and opens the link only if it is on our own origin.

### WhatsApp Cloud API templates

Templates must be approved in Meta Business Manager, in `ta` and `en`, with these names
and body parameters:

| Kind | Template | `{{1}}` | `{{2}}` |
|---|---|---|---|
| pairing OTP | `kural_helper_code` | 6-digit code | — |
| paired | `kural_helper_paired` | "You are now X's Kural helper" | — |
| approval | `kural_approval_request` | masked summary | link |
| secret | `kural_secret_request` | masked summary | link |
| removed | `kural_helper_removed` | "You are no longer …" | — |

Only the API process holds `WHATSAPP_TOKEN` (worker/beat get it blanked). Errors are
logged as HTTP status only (responses can echo the number).
