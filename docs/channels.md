# Channels (v2)

Kural can be reached three ways: the PWA, WhatsApp and a phone call. All three share one
**Conversation Engine** (`kural/conversation/engine.py`). A channel only translates input
and output. It never plans, mints tokens, drives a browser or decides anything, and an
import-linter contract enforces that for `kural.channels`.

Status: Phase 1 built the engine, the channel abstraction, the per-number conversation
state and a fake channel. Phase 3 added the real WhatsApp channel and Phase 4 the phone
channel (both below). The fake channel still runs every guarantee test against the real
worker.

## Pieces

| Piece | Path | What it does |
|---|---|---|
| Contracts | `kural/contracts/channel.py` | `ChannelMessage`, `ChannelIdentity`, `Capabilities`, `Assurance` |
| Adapter protocol | `kural/channels/base.py` | `receive`, `send_text`, `send_audio`, `request_confirmation`, `request_secret`, `capabilities` |
| Identity | `kural/channels/identity.py` | `ref_hash` (HMAC of the channel address), `resolve`, `link` |
| Fake channel | `kural/channels/fake.py` | records its outbox; `whatsapp_like()` / `phone_like()` |
| PWA | `kural/channels/pwa.py` | capabilities only; its transport is still the v1 REST + WebSocket API |
| Engine | `kural/conversation/engine.py` | v1's run logic, moved out of the HTTP router unchanged: `start`, `confirm`, `store_secret`, `cancel`, read-back |
| Session | `kural/conversation/session.py` | turn state per channel address and how run events are said on a channel |
| Dev endpoints | `kural/api/routers/dev_channels.py` | `/dev/channels/{whatsapp,phone}/{link,message,sync}`; `APP_ENV=dev` only |
| WhatsApp | `kural/channels/whatsapp/` | webhook signature check and parsing, voice-note media, Cloud API adapter, templates |
| Inbound | `kural/conversation/inbound.py` | replay and age checks, linking, voice notes → STT, per-number lock, following run events |
| Linking | `kural/conversation/linking.py` | 6-digit link codes from the PWA |
| App links | `kural/conversation/app_link.py` | single-use "open the app" links for secrets and confirmations |
| Routes | `kural/api/routers/channels.py` | `/channels/whatsapp/webhook`, `/me/channels…` |
| Phone | `kural/channels/phone/` | 8 kHz μ-law audio and VAD, Twilio/Exotel/fake providers, the call adapter |
| Calls | `kural/conversation/call.py` | one call: language, link code, PIN, talk, keypad, barge-in, silence, limits |
| Phone PIN | `kural/conversation/phone_pin.py` | Argon2id PIN, attempts, back-off lockout, helper alert once per window |
| Phone routes | `kural/api/routers/phone.py` | `/channels/phone/{provider}/webhook`, `/channels/phone/{provider}/media`, `/me/phone-pin` |

## Capabilities

| Channel | audio in | audio out | DTMF | buttons | secure input | app links |
|---|---|---|---|---|---|---|
| PWA | yes | yes | no | yes | yes (secret form) | n/a |
| WhatsApp | yes (voice notes) | yes (voice notes) | no | yes | **no** | yes |
| Phone | yes | yes | yes | no | yes (DTMF), only if the provider keeps digits out of recordings and transcripts (D4) | no |

## Assurance: how well Kural knows who is on the channel

| Level | Meaning | Can confirm a write? | Can enter a secret? |
|---|---|---|---|
| `session` | a passkey/OTP PWA session | yes | yes |
| `pin` | a caller who entered their phone PIN on this call (Phase 4) | yes | yes, by DTMF only |
| `channel` | only the channel address is known (a linked WhatsApp number, or a caller before the PIN) | **no**: the read-back is said, then "confirm in the Kural app or through your helper" | **no** |

A phone number alone is not identity: SIM swaps happen, phones are shared and caller ID
can be spoofed. That is why a WhatsApp "yes" never mints a token (D3 in
[v2-plan.md](v2-plan.md)).

## Turn state

The PWA keeps its own client-side state. Other channels are stateless message streams, so
`session.py` keeps one encrypted Redis record per channel address
(`conv:{channel}:{ref_hash}`, field `conv_state`, TTL `CHANNEL_CONVERSATION_TTL_S`,
1 hour by default):

```mermaid
stateDiagram-v2
    [*] --> listening
    listening --> clarifying: dialog needs a slot / offer
    clarifying --> clarifying: answer
    clarifying --> running: run started
    listening --> running: run started
    running --> confirming: confirm.required
    running --> secret: secret.required
    running --> guardian: guardian.pending
    confirming --> running: yes (token) / no (declined)
    confirming --> guardian: yes, helper must approve
    secret --> running: DTMF digits (phone, PIN assurance)
    guardian --> running: guardian.result
    running --> listening: run.finished / blocked / cancelled
    running --> reminding: run.finished with a due date (Phase 6)
    listening --> reminding: document read with a due date
    reminding --> listening: yes (reminder created) / no
    listening --> form: planner picked a form skill (Phase 7)
    form --> form: answer / back / skip / change / photo (WhatsApp)
    form --> listening: "stop" (draft saved) / file needed on a call
    form --> running: "ready" (run created; read-back at the submit step)
```

## Rules the session enforces

1. **Buttons and keys are just words.** A WhatsApp Yes/No button and phone DTMF `1`/`2`
   become "yes"/"no". They go through the same deterministic matcher
   (`kural/guard/confirm.py`) and the same Guard token flow as a spoken answer. Any other
   key is "unclear", never a yes. Outside a question, `*` repeats and `0` asks for slower
   speech.
2. **What the user hears before confirming is the Guard's read-back**, built by the Guard
   from the run's own values, never the executor's claim (`engine.with_guard_readback`).
3. **`channel` assurance never confirms a write** (table above).
4. **Secrets are taken only from secure input.** On a phone call at `pin` assurance, the
   digits go to `engine.store_secret`, the same function the PWA's `POST …/secret` uses
   (Redis, 30 s TTL, executor `GETDEL`). Anything typed or said while a secret is pending
   is dropped unread: it is not echoed, logged or stored, and the user is told to use the
   PWA or their helper.
5. **No bearer links over a channel.** Signed file and CAPTCHA links stay in the PWA.
   Chat history outlives their 5-minute life, and phones are shared. The only links a
   channel sends are app links (below), which open nothing without the user's own
   sign-in.
6. **Only metadata is logged.** `channel_messages` holds the direction, kind, language and
   time, never the words, digits or media. It is purged after
   `CHANNEL_MESSAGE_RETENTION_DAYS` (30) and erased with the account.
7. **An unlinked address gets nothing**: no planner call and no run, only "this number
   isn't linked" (or the link-code answer).
8. **"Shall I remind you?"** (Phase 6, `docs/reminders.md`): after a due date is read
   out, a yes (word, Yes button or keypad `1`) through the same matcher creates one
   reminder; on WhatsApp it also turns WhatsApp reminders on for that number (D11).
   "Stop reminders" cancels them all. Reminders themselves never start a turn or a run.
9. **Forms** (Phase 7, `docs/form-copilot.md`): while a form is open, each message is
   an answer to its current question; "back", "skip", "change …", "review" and "ready"
   are fixed whole-utterance commands. A WhatsApp photo or PDF sent then is the form's
   attachment (not a document to read). "stop" saves the draft. "ready" only creates the
   run: the submit is confirmed like any write, so on WhatsApp (`channel` assurance) it
   goes to the app or the helper. A call can't carry a file: the draft waits for the app
   or WhatsApp.
10. **"Unlink this number"** (a fixed list of phrases in Tamil and English) asks a yes/no
   question through the same deterministic matcher, then revokes the link. It needs no
   token: unlinking only removes access.

## Identity and linking

The raw address (WhatsApp `wa_id`, caller number) is stored only as
`ref_hash = HMAC-SHA256(pepper, "channel-ref:" + channel + ":" + address)`. The
`channel-ref:` prefix keeps these hashes distinct from OTP contact hashes of the same
number. A partial unique index allows one active account per address. Besides the hash
only the last 4 digits are kept, so the Channels screen can say "WhatsApp, ending 3210".
Phone PINs (Argon2id, back-off locks) arrive in Phase 4.

### Link codes

```mermaid
sequenceDiagram
    participant U as User (PWA, passkey)
    participant API
    participant R as Redis
    participant W as WhatsApp number
    U->>API: POST /me/channels/link-code (recent re-auth)
    API->>R: HMAC(code) → user, 10 min, replaces the user's last code
    API-->>U: 6 digits (shown once)
    W->>API: webhook: "482193" (signed by Meta)
    API->>R: per-number tries ≤ 5/h; global misses < 200/h; GETDEL HMAC(code)
    API->>API: channel_identities: ref_hash + last 4, method link_code
    API-->>W: "This number is now linked"
```

A code is single-use, bound to one channel, and stored only as an HMAC. Wrong codes count
per number (5 an hour) and globally (200 misses an hour pause all redemptions), so the
10^6 codes can't be swept from many numbers. Guardian-assisted onboarding (a helper sets
up the passkey on their own phone and links the user's number on a call) arrives with the
phone channel in Phase 4.

## WhatsApp (Phase 3)

```mermaid
sequenceDiagram
    participant WA as WhatsApp Cloud API
    participant H as Webhook route
    participant I as inbound.py
    participant S as session.py / engine
    participant X as Executor
    WA->>H: POST delivery + X-Hub-Signature-256
    H->>H: HMAC check over the raw body (401 if wrong; nothing parsed)
    H-->>WA: 200 at once
    H->>I: background task
    I->>I: message id seen? (7 days) · older than 15 min? · per-number lock
    I->>WA: voice note: GET media (size cap, magic bytes)
    I->>I: ffmpeg in a child process (rlimits, timeout) → WAV → STT; audio dropped
    I->>S: ChannelMessage, assurance "channel"
    S->>X: start run (planner → signed skill)
    X-->>S: run events (Redis)
    S-->>WA: text + TTS voice note per reply (session messages)
    Note over S,WA: confirm.required → Guard read-back + "confirm in the app" link
    Note over S,WA: secret.required → "type it safely in the app" link
```

- **Webhook**: `GET /channels/whatsapp/webhook` answers Meta's verify-token handshake.
  `POST` checks `X-Hub-Signature-256` (HMAC-SHA256 of the raw body with the app secret,
  constant-time compare) before parsing. Without `WHATSAPP_APP_SECRET` the channel is off
  and every delivery gets 503.
- **Replays**: every message id is remembered (hashed) for 7 days, the length of Meta's
  retries. A message more than `WHATSAPP_MAX_MESSAGE_AGE_S` (15 min) old is answered
  "it reached me late" and not acted on, so a delayed retry can't start a run.
- **Buttons**: only Kural's own ids (`kural_yes`, `kural_no`) count. Any other reply id is
  dropped, so a forged payload can't carry text into the matcher.
- **Voice notes**: downloaded with a 2 MB cap (the declared size is not trusted), typed by
  magic bytes, decoded by ffmpeg with CPU, memory, file and time limits and a 120-second
  cap, transcribed, then dropped. Audio is never stored.
- **Photos and PDFs** go to the document reader, not the planner: downloaded with the
  document cap (5 MB), parsed in its limited child process, explained from grounded
  fields only, and the file dropped. "delete that document" deletes the last one. A
  document never starts a run (`docs/document-reader.md`).
- **Replies**: text plus a TTS voice note, while the 24-hour window is open. After it
  closes, one content-free template (`kural_update_ready`, see
  `kural/channels/whatsapp/templates/`) is sent per closed window, and the user hears the
  update with "repeat".
- **Writes** (D3): the Guard's read-back is said, then an app link. A "yes" typed or
  pressed in WhatsApp is answered "confirm in the Kural app" and mints nothing.
- **Secrets**: never asked for in chat. The user gets an app link; anything typed while a
  secret is pending is dropped unread.

### App links

An app link is `{PUBLIC_APP_URL}/continue#l=<random id>`. It is not a bearer link:

- the id is in the URL fragment, so it never reaches a server log;
- it opens nothing by itself: the PWA page calls `POST /me/channels/continue` with the
  user's own session, and only the run's owner gets the run back;
- it is single-use (a wrong user's attempt spends it too) and lives 5 minutes;
- the run then shows in the PWA as in v1: the Guard's read-back with the confirm dialog,
  or the secret form that posts to `POST /runs/{id}/steps/{step}/secret`.

Deleting an account removes its channel identities, phone PIN, message metadata and
usage counters, so the number no longer reaches the account.

## Phone calls (Phase 4)

```mermaid
sequenceDiagram
    participant C as Caller
    participant P as Provider (Twilio / Exotel)
    participant W as Webhook route
    participant M as Media socket
    participant K as call.py
    participant S as session.py / engine
    C->>P: calls the Kural number
    P->>W: answer webhook (Twilio: X-Twilio-Signature)
    W->>W: signature check over the configured public URL
    W-->>P: TwiML: open the stream with a 60 s single-use token
    P->>M: WebSocket + start(token)
    M->>K: token redeemed → caller number (from the signed webhook only)
    K->>C: greeting: 1 Tamil, 2 English (3–5 not reviewed yet)
    C->>K: keypad: link code (new number) → PIN (Argon2id)
    Note over K: no STT during link code, PIN or secret: speech there is never transcribed
    C->>K: speech (VAD → 16 kHz WAV → STT) or keys
    K->>S: ChannelMessage, assurance "pin"
    S-->>K: replies → TTS → 8 kHz μ-law frames, barge-in clears them
    Note over K,S: confirm: Guard read-back, "press 1 or say yes" → same token flow
    Note over K,S: secret: keyed + "#", only with PHONE_DTMF_SECRETS (D4); else app or helper
```

- **Providers** (`TELEPHONY_PROVIDER`): `twilio` (answer webhook signed with
  `X-Twilio-Signature`, HMAC-SHA1 over the public URL and sorted form; the URL comes from
  `PHONE_PUBLIC_BASE_URL`, never from the Host header), `exotel` (the stream URL carries
  `EXOTEL_STREAM_SECRET`; audio is 8 kHz linear PCM, converted to μ-law), or `fake` (dev
  and tests only, refused unless `KURAL_ENV` is dev/test). `none` turns the channel off.
- **Stream token**: the answer webhook mints a random token (stored hashed, 60 s,
  single-use) that binds the media socket to the verified call. A socket without it is
  closed before any audio is read.
- **Who is calling**: an unknown number hears "key in the 6-digit code from the Kural
  app" (the same link codes as WhatsApp). A linked number must enter its **phone PIN**
  before anything else; the PIN is set in the PWA (Channels screen) after a passkey/OTP
  re-auth. Stricter than the brief, on purpose: there are no public lookups by phone yet,
  so no task runs without the PIN.
- **PIN**: exactly 6 digits when set (K-14); no easy ones (`123456`, `000000`, a run up
  or down, a short block repeated such as `121212`); hashed with Argon2id. A PIN set before
  this rule (4 or 5 digits) keeps working until the user changes it; it is keyed with `#`.
  `PHONE_PIN_MAX_ATTEMPTS` (5) wrong tries lock it across calls. **The first lock is short**
  (`PHONE_PIN_LOCKOUT_S`, 5 min) and **each lock in a row lasts twice as long**, up to
  `PHONE_PIN_LOCKOUT_MAX_S` (6 h); a right PIN, a new PIN, or a quiet day
  (`PHONE_PIN_STRIKE_DECAY_S`) sets the count back. The user's helper is told
  (`pin_locked`, a content-free template) **once per `PHONE_PIN_HELPER_WINDOW_S`** (a day),
  not once per lock. Setting a new PIN in the PWA unlocks it at once.
- **Why the lock is per account, not per caller** (K-14): a call tells us its source only by
  the caller number, which is exactly what a spoofer copies, so a lock keyed on the number
  cannot tell attacker from owner, and without any lock a spoofer could guess freely. The
  harm of a spoofed lock is therefore kept small instead: the first lock lasts minutes, it
  stops only the phone channel (the app, WhatsApp and the helper are untouched), and the
  owner ends it by setting a new PIN in the app. The repeated-lock back-off does make a
  persistent spoofer's later locks longer (up to 6 h); that is the price of keeping
  guessing at about 5 tries per lock (a 6-digit PIN would take decades).
- **Keys**: `1` yes / `2` no only while a yes/no question is open; `*` repeat; `0` slower
  speech. They are words for the deterministic matcher, never a shortcut to a token.
- **Speech**: energy VAD with a warm-up that measures the line, hysteresis and a 15 s cap;
  utterances are upsampled to 16 kHz WAV for STT and dropped. Talking over Kural stops
  its speech at once (barge-in: the queued frames and the provider's buffer are cleared).
- **Silence**: after `PHONE_SILENCE_PROMPT_S` Kural asks "are you still there?"; after
  three, it says goodbye and hangs up. No language chosen in 6 s → Tamil.
- **Writes**: the Guard's read-back, then "press 1 or say yes". At `pin` assurance that
  yes goes through `engine.confirm` exactly like the PWA's (token bound to the values).
- **Secrets** (D4): `PHONE_DTMF_SECRETS=false` by default. Then a secret step is answered
  "enter it in the Kural app, or ask your helper" and keyed digits are dropped. When the
  operator confirms the provider keeps DTMF out of recordings and transcripts, it can be
  turned on: digits are collected until `#`, go straight to
  `engine.store_secret` (Redis, 30 s) and are never transcribed, logged or stored.
- **Recording**: none. Kural never asks the provider to record; research recording with
  spoken consent is not built (see v2-plan.md).
- **Hanging up** stops a run that was waiting on the caller (confirmation or secret):
  nobody else could answer it, and the next call starts a fresh conversation.
- **Cost controls**: `PHONE_MAX_CALL_S` per call, `PHONE_DAILY_SECONDS_PER_USER` (in
  `usage_quotas`), `PHONE_CALLS_PER_NUMBER_PER_HOUR`, and `PHONE_GLOBAL_DAILY_SECONDS`
  across all callers; over a limit the caller hears "busy, call later" (in Tamil and
  English, before a language is chosen). Metrics: `kural_call_seconds_total`,
  `kural_calls_total{outcome}`.
- **Not built** (needs a provider account or a later phase): outbound calls (reminders
  go by web push or WhatsApp, D12), SMS/WhatsApp call summaries, guardian-assisted onboarding (D10 in
  v2-plan.md).

## Testing

- `tests/unit/test_whatsapp.py`: signatures, parsing (forged button ids, statuses, junk),
  magic-byte sniffing, sandboxed transcode both ways, download caps, the 24-hour window
  and its one template, button ids, no secure input, link-code shapes.
- `tests/integration/test_whatsapp.py`: signed webhooks against a fake Graph API and the
  real worker: verify handshake, unsigned and forged deliveries, unlinked numbers,
  single-use and rate-limited link codes, replays and late messages, a read by text and by
  voice note, a write that needs the app, the app link (once, owner only), a secret canary
  absent from provider payloads, logs, the database and Redis, unlinking by voice and from
  the PWA.

- `tests/unit/test_phone.py`: μ-law and resampling, VAD (warm-up on a noisy line, caps),
  Twilio signatures and TwiML, Exotel stream secret, PIN shapes.
- `tests/integration/test_phone.py`: calls over the media socket against the real worker:
  the single-use stream token, nothing before the PIN (and speech there never reaches
  STT), lockout across calls with the helper told, a read by speech, a write confirmed by
  keypad, a DTMF secret canary absent from logs, the database, Redis and speech, secrets
  off (and the run stopped on hang-up), barge-in, and the per-number call limit.
- `evals/telephony`: codec SNR, VAD at 30/20/10 dB line noise and on noise alone, and
  every key in every phase through the matcher (false yes must be 0).

- `tests/unit/test_channels.py`: contracts, `ref_hash`, button/DTMF mapping, rendering
  rules per channel and assurance, no bearer links.
- `tests/integration/test_channels.py`: the v1 guarantees over the fake WhatsApp and phone
  channels against the real worker:
  - no token without a clear yes, and none from a `channel`-assurance yes;
  - a DTMF yes goes through the token flow;
  - a "no" declines;
  - a value swap stops the run;
  - a second yes mints nothing;
  - a chat and a DTMF secret canary never reach logs, the database or Redis;
  - "stop" while a secret is pending cancels the run;
  - an unlinked address gets nothing.
- `tests/integration/test_migrations.py`: the models and the migrations describe the same
  schema.
