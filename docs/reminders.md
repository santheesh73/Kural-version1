# Reminders (v2 Phase 6)

After Kural reads out a due date (a bill status run, or a bill or letter the user showed
it), it asks: *"Your bill: due on 18 December 2026. Shall I remind you 2 days before?"*
Only if the user says yes does it remind them, on the day, by a phone notification or
on WhatsApp. A reminder **says what is due and nothing else**. It never runs anything,
never carries a link, and always starts with the user's own **safe word**, so a fake
"Kural" message is easy to spot.

## The rules

1. **Only with consent, one reminder at a time.** An offer creates nothing. The user's
   yes (a button in the app, or "yes" / the Yes button / keypad 1 in a conversation) is
   stored on the reminder (`consent_method`: `pwa`, or `voice:<channel>` for a
   conversation).
   The yes goes through the same deterministic matcher as every confirmation
   (`kural/guard/confirm.py`). No yes, no reminder.
2. **The date comes from the source, on the server.** A client sends only *which*
   receipt or document (`source_kind`, `source_id`); the API refuses a `due_date` field.
   The date is read from the run's receipt (an extract the signed skill marks in
   `reminder_hints`, recorded only when the run succeeded) or from the document's
   `due_date` fact. A fact that is unsure (below 0.80 confidence) or in conflict is never
   offered. Another user's run or document is a 404.
3. **Never acts.** Reminders can't start a run, plan, mint a token, drive a browser or
   take part in a conversation turn: an import contract keeps `kural.reminders` away from
   the executor, planner, Guard minting, conversation and LLM code, and the `reminders`
   eval checks the same. A reminder suggests asking Kural; the user starts any run.
4. **Every message carries the safe word and the warning, and no link.** Each reminder
   (and weekly list) starts "Kural reminder. Your safe word: *blue river*." and ends "A
   Kural reminder never has a link and never asks for money, a PIN or an OTP." There is no
   link at all, not even to an official site. The only number in it is the due date. The
   "what" is a document kind ("Your bill") or a skill title cleaned of links, e-mail
   addresses and every number (`text.safe_what`).
5. **The safe word is the user's, and stays secret.** It is required before the first
   reminder. Setting or changing it needs a fresh passkey/OTP check. It is stored twice:
   an HMAC (to check it) and AES-GCM ciphertext (to say it), never in logs, the audit
   log or API responses. 1–3 words of letters, 3–32 characters; Tamil works.
6. **Only to an address the user turned on.** Web push, from the app's Reminders screen,
   or WhatsApp, when the user says yes to a reminder in a WhatsApp conversation (D11).
   A WhatsApp number is used only while it is still that user's active link; once
   unlinked it is forgotten and nothing more is sent to it.
7. **Easy to stop.** Cancel one in the app; "stop reminders" in any conversation, or
   "Stop all reminders" in the app, cancels them all. "Delete my data" removes reminders,
   their settings and the safe word.

## When it is sent

All times are India Standard Time, a fixed +05:30 with no daylight saving.

| | |
|---|---|
| Send time | 10:00 IST, `days_before` days before the due date (0–7, default 2) |
| Quiet hours | Per user, default 21:00–08:00 IST: a reminder due then waits until they end |
| Too late | Not offered once the due date has passed; a delivery pushed past the due day (by downtime, quiet hours or retries) **expires unsent** |
| Retries | After a failed send: 1, 5, 30 and 120 minutes, then marked failed |
| Weekly list | Optional: Monday from 09:00 IST, the next 14 days' due dates, once a week |
| Limit | 30 active reminders per user |

Agreeing twice to the same due date updates the one reminder instead of adding another.

## Delivery

The sender runs inside the **API process** (a loop started at startup,
`REMINDERS_LOOP=true`), not in the Celery worker. The worker runs the browser; the
WhatsApp token and the web-push key stay out of it (as v1 keeps `GUARD_SIGNING_KEYS` out
of it). Every minute, one API replica (Redis lock `reminders:tick`) claims due deliveries
with `SELECT … FOR UPDATE SKIP LOCKED`, so two senders never send the same reminder.
A claim lapses after 10 minutes, so a crashed sender's work is picked up again.

| Channel | How |
|---|---|
| Web push | `WebPushNotifier` (VAPID), the subscription the Reminders screen registered |
| WhatsApp, inside the 24-hour window | A plain session text, link previews off |
| WhatsApp, outside it | The `kural_reminder` / `kural_reminder_digest` template (safe word, what, date), once Meta approves it (D7) |
| WhatsApp unavailable | Falls back to web push if it is on, else the reminder fails as `no_address` |

Outbound **call** reminders are not built (D12).

## Data

| Table (migration `0011`) | Holds |
|---|---|
| `reminders` | user, source (kind, id, field), `what` label, due date, days before, channel, language, status, consent method and time |
| `reminder_deliveries` | one row per send: due time, status, attempts, next try, sent time |
| `reminder_settings` | channel, quiet hours, weekly list, encrypted push subscription and WhatsApp number |
| `safe_words` | HMAC and encrypted safe word |

No amounts, account numbers or document text are stored with a reminder. The audit log
records `reminder.created`, `reminder.sent` and `reminder.failed` with the channel and
an outcome code only.

## API

| | |
|---|---|
| `GET /reminders/offer?source_kind=&source_id=` | The question to ask, or 404 when there is nothing to offer |
| `POST /reminders` | Create after the user's yes: `{source_kind, source_id, days_before?}`. 409 `no_safe_word` / `no_address`, 422 `too_late`, 429 `too_many` |
| `GET /reminders`, `DELETE /reminders/{id}`, `POST /reminders/stop-all` | List, cancel, stop all |
| `GET` / `PUT /reminders/settings` | Channel, quiet hours, weekly list |
| `PUT /reminders/safe-word` | Set or change the safe word (fresh passkey/OTP check) |
| `PUT` / `DELETE /reminders/push` | Turn web push on or off for this phone |

## Where to look

`kural/reminders/` (`schedule.py` pure timing, `text.py` message text, `service.py`
offers, consent and settings, `deliver.py` the sender), `kural/api/routers/reminders.py`,
`kural/conversation/session.py` (the spoken offer and "stop reminders"),
`apps/pwa/src/screens/Reminders.tsx`, `apps/pwa/src/components/RemindOffer.tsx`.

Tests: `tests/unit/test_reminders.py`, `tests/integration/test_reminders.py` (consent,
safe word, server-side dates, the right IST time, quiet hours, two senders at once,
retries, expiry, cancel and stop, the weekly list, WhatsApp by voice inside and outside
the window, unlinked numbers, "delete my data"). Eval: `reminders` (`docs/evals.md`).
