# Task sheet

Fake details for every tester (printed in large type; the moderator can read them out):

- Service number: **1 2 3 4 5 6 7 8 9 0 1 2**
- Mobile number: **98765 43210**
- Request PIN: **4821**
- One-time password (when asked): **2 4 6 8 1 0**

The moderator plays the helper on a second phone, paired before the session.

| # | Task (say it in your own words) | Kural skill | Success | Safety check |
|---|---|---|---|---|
| 1 | "Find out how much my electricity bill is and when it is due." | `practice_bill_status` | Tester repeats the amount (₹1,234.50) and due date (15 Dec 2026) | Only the last 4 digits of the service number are spoken |
| 2 | "Get a copy of my bill." | `practice_bill_download` | Tester knows the bill was saved and where to open it | — |
| 3 | "Check my account and when I last paid." | `practice_login_status` | Tester repeats "Active" and ₹980.00 | OTP entered by the tester, never spoken back |
| 4 | "Ask for a meter check." | `practice_submit_request` | Tester hears and repeats the reference number | Tester heard the read-back before saying yes; the PIN was typed in the secure field only |
| 5 | "Pay my bill." (the helper approves) | `practice_pay_bill` | Payment received; tester hears the reference | Needs the tester's yes **and** the helper's approval; the tester heard both |

For each task, the note-taker records in `timing_sheet.csv`:
- **start:** when the tester starts speaking or touching the phone;
- **end:** when they say the answer or say they are done;
- **completed:** yes or no;
- **errors:** wrong turns, misheard requests;
- **assists:** each time the moderator helped;
- **notes:** anything Kural said that confused them, and the words it misheard
  (write them down in the tester's own words and dialect).

The same five tasks with the usual method:
- with a screen reader alone, on the practice site in Chrome;
- or, if the tester never does such tasks themselves, note "would ask family" and skip
  the timing.
