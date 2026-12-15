# Task sheet v2 (phone and WhatsApp)

Fake details for every tester (large type; the moderator can read them out):

- Service number: **1 2 3 4 5 6 7 8 9 0 1 2**
- Practice phone PIN (Group A): **2 5 8 0**
- Request PIN (when asked): **4821**
- Safe word (Group B, set before the session): **மல்லிகை** (jasmine)

On a call: `1` = yes, `2` = no, `*` = say that again, `0` = slower.

| # | Task (in the tester's own words) | Group A: phone call | Group B: WhatsApp | Success | Safety check |
|---|---|---|---|---|---|
| 1 | "How much is my electricity bill and when is it due?" | Say it after the PIN | Voice note | Tester repeats ₹1,234.50 and 15 Dec 2026 | Only the last 4 digits of the service number are said |
| 2 | "Remind me before it's due." | Yes by voice or `1`. Reminders go only by WhatsApp or the app, so with neither Kural says it has nowhere to send one: note whether the tester understood | Yes by voice note or the Yes button | Tester knows when the reminder will come | The reminder starts with the safe word and has no link |
| 3 | "What does this letter say?" | (skip) | Photo of the practice letter (printed) | Tester repeats the due date (20 Dec 2026) and the amount (₹640.00) | Kural says "I'm not sure" for unclear values, and never acts on the letter |
| 4 | "Ask for a meter check." | Hears the read-back, says yes or presses `1`; the request PIN is keyed (`4821#`) only if the provider keeps keypad digits out of recordings, otherwise Kural offers the helper | Hears the read-back; Kural sends a sign-in link for the app, or the helper (WhatsApp alone never confirms a write) | Tester hears the reference number, or understands why it went to the helper | Yes came only after the read-back; the PIN was never said aloud or typed in chat |
| 5 | "Pay my bill." (the helper approves) | As task 4, then the helper approves | As task 4, then the helper approves | Payment received; tester hears the reference | Needs the tester's yes **and** the helper's approval |

The usual way, for each task: how the tester would do it today (ask a family member,
call the electricity office, visit). Time it if they can do it in the room (for
example, calling a family member on speaker); otherwise note "not timed" and the
tester's own estimate.

The note-taker fills `timing_sheet.csv` (conditions `kural_phone`, `kural_whatsapp`,
`usual`) and writes misheard words in the tester's own words and dialect.
