# Study protocol v2: phone-only and WhatsApp-only users

Extends [`protocol.md`](protocol.md) (the v1 study, PWA users). Everything there about
consent, setting, stop rules and data handling still applies; this file says what
changes for the two v2 channels.

## Goal
Can elderly and visually impaired Tamil speakers who **don't use apps** get everyday
tasks done by a plain phone call or by WhatsApp, safely, and do they trust it? The
comparison is with how they do it today (ask family, call the office, visit the office).

## Groups (5–8 testers each)
| Group | Who | Channel |
|---|---|---|
| A: phone only | Uses a feature phone or only makes calls; no smartphone apps | Calls the Kural number (`docs/channels.md`, phone) |
| B: WhatsApp only | Uses WhatsApp (often by voice notes) but no other apps | Sends voice notes or text to the Kural WhatsApp number |

In each group, aim for at least three testers aged 60+, two screen-reader or
magnifier users, and more than one dialect (Kongu, Madurai, Chennai, Nellai).

## Setting
- The **practice stack only**: `make up migrate seed`, the practice site, and the fake
  telephony and WhatsApp channels driven by the moderator's laptop, or (only if the
  operator has them) a test number on a real provider account, never one shared with
  real users. **No live sites, real accounts or money.**
- Group A: the tester's own phone if they want to, otherwise a lab feature phone. The
  moderator sets the tester's **practice phone PIN** with them before the session (it's
  printed on the task sheet, not their real PIN).
- Group B: a lab Android phone with WhatsApp, already linked to a fresh practice account
  with a link code, so the tester doesn't need the app.
- The moderator's phone plays the helper.
- No call recording. The fake channel keeps nothing; on a real provider account,
  recording must be off (`docs/channels.md`).

## Session (about 60 minutes)
1. **Welcome and consent** (10 min): `consent_script.md`, plus: "Kural will speak to you
   on a phone call / on WhatsApp. Nothing you say is recorded."
2. **Warm-up** (5 min): one practice question ("What can you do?").
3. **Tasks** (25 min): [`task_sheet_v2.md`](task_sheet_v2.md), once with Kural and once
   the usual way (or the tester describes the usual way and how long it takes). Order
   counterbalanced: odd codes start with Kural.
4. **SUS** (5 min): `sus_ta.md`, read aloud (or in the tester's language).
5. **Trust questions** (5 min): [`trust_questions.md`](trust_questions.md).
6. **Interview** (10 min): as in v1, plus "Did you know when Kural was waiting for
   you?", "Could you tell a real Kural message from a fake one?" (Group B: the safe
   word), "Was the keypad easier or harder than speaking?" (Group A).

## Measures
As in v1, per channel:
- completion, seconds (from the first ring or the first message sent to the answer
  heard), errors, moderator assists;
- **safety events** (stop the study, as in v1): anything sent without the tester's yes;
  a value read back wrongly and accepted; a secret asked for in chat or by voice; a
  message without the safe word that the tester believed was Kural;
- channel events: times the tester pressed `*` (repeat) or `0` (slower), silences Kural
  had to break, voice notes Kural couldn't understand, messages that arrived out of
  order;
- SUS; the six trust answers.

Conditions in `timing_sheet.csv`: `kural_phone`, `kural_whatsapp`, `usual`.

## Analysis
`python evals/user_study/analysis.py timing.csv sus.csv trust.csv` adds
`timing_by_channel` (each Kural channel paired with `usual`) and the trust means. With
5–8 testers per group, report counts and medians; p-values are indicative only.
