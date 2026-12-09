# Channels (v2)

Kural can be reached three ways: the PWA, WhatsApp and a phone call. All three share one
**Conversation Engine** (`kural/conversation/engine.py`). A channel only translates input
and output. It never plans, mints tokens, drives a browser or decides anything, and an
import-linter contract enforces that for `kural.channels`.

Status: Phase 1 built the engine, the channel abstraction, the per-number conversation
state and a fake channel. The real WhatsApp adapter comes in Phase 3 and the phone adapter
in Phase 4. Until then the fake channel runs every guarantee test against the real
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

## Capabilities

| Channel | audio in | audio out | DTMF | buttons | secure input |
|---|---|---|---|---|---|
| PWA | yes | yes | no | yes | yes (secret form) |
| WhatsApp | yes (voice notes) | yes (voice notes) | no | yes | **no** |
| Phone | yes | yes | yes | no | yes (DTMF), only if the provider keeps digits out of recordings and transcripts (D4) |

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
   Chat history outlives their 5-minute life, and phones are shared.
6. **Only metadata is logged.** `channel_messages` holds the direction, kind, language and
   time, never the words, digits or media. It is purged after
   `CHANNEL_MESSAGE_RETENTION_DAYS` (30) and erased with the account.
7. **An unlinked address gets nothing**: no planner call and no run, only "this number
   isn't linked".

## Identity and linking

The raw address (WhatsApp `wa_id`, caller number) is stored only as
`ref_hash = HMAC-SHA256(pepper, "channel-ref:" + channel + ":" + address)`. The
`channel-ref:` prefix keeps these hashes distinct from OTP contact hashes of the same
number. A partial unique index allows one active account per address. Linking from the
PWA with a short link code, and guardian-assisted onboarding, arrive in Phase 3. Phone
PINs (Argon2id, lockout) arrive in Phase 4.

Deleting an account removes its channel identities, phone PIN, message metadata and
usage counters, so the number no longer reaches the account.

## Testing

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
