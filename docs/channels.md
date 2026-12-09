# Channels (v2)

Kural can be reached three ways: the PWA, WhatsApp and a phone call. All three share one
**Conversation Engine** (`kural/conversation/engine.py`). A channel only translates input
and output. It never plans, mints tokens, drives a browser or decides anything, and an
import-linter contract enforces that for `kural.channels`.

Status: Phase 1 built the engine, the channel abstraction, the per-number conversation
state and a fake channel. Phase 3 added the real WhatsApp channel (below). The phone
adapter comes in Phase 4. The fake channel still runs every guarantee test against the
real worker.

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
8. **"Unlink this number"** (a fixed list of phrases in Tamil and English) asks a yes/no
   question through the same deterministic matcher, then revokes the link. It needs no
   token: unlinking only removes access.

## Identity and linking

The raw address (WhatsApp `wa_id`, caller number) is stored only as
`ref_hash = HMAC-SHA256(pepper, "channel-ref:" + channel + ":" + address)`. The
`channel-ref:` prefix keeps these hashes distinct from OTP contact hashes of the same
number. A partial unique index allows one active account per address. Besides the hash
only the last 4 digits are kept, so the Channels screen can say "WhatsApp, ending 3210".
Phone PINs (Argon2id, lockout) arrive in Phase 4.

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
  cap, transcribed, then dropped. Audio is never stored. Photos and documents get
  "I can't read these yet" until the document reader (Phase 5).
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
