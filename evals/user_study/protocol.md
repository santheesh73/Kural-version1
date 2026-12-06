# Study protocol

## Goal
Can blind, low-vision and elderly Tamil speakers complete everyday website tasks by
voice with Kural, safely and at least as quickly as with their current method? Do they
trust what Kural says and does?

## Participants (5–10)
- Adults (18+) who use a phone daily, and either use a screen reader (TalkBack) or have
  difficulty reading screens. Aim for a spread:
  - ages, with at least two testers aged 60+;
  - dialects: Kongu, Madurai, Chennai, Tanglish speakers;
  - at least two first-time voice-assistant users.
- Exclusions: anyone who cannot give informed consent themselves.
- Recruitment goes through local blind associations and senior-citizen groups. Give a
  fixed thank-you payment whatever the outcome; don't tie it to task success.

## Setting and equipment
- The tester's own Android phone where possible (TalkBack on, as usual), or a lab phone.
- The local Kural stack (`make up migrate seed`) and the practice site. **No live
  sites, no real accounts, no real money.** Each tester gets a fresh dev account, and a
  moderator's phone plays the helper.
- A quiet room. The session needs one moderator and one note-taker.

## Session (about 60 minutes)
1. **Welcome and consent** (10 min): read `consent_script.md`; answer questions; record
   consent. No audio or video recording unless the tester agreed to that separately.
2. **Practice Mode** (10 min): the tester goes through Kural's Practice Mode lessons.
   The moderator helps only if asked.
3. **Tasks** (25 min): the five tasks in `task_sheet.md`, each done twice:
   - once with Kural;
   - once with the tester's usual method (screen reader alone, or describe what they
     would normally do).

   Counterbalance the order across testers:
   - odd participant codes start with Kural;
   - even codes start with their usual method.

   The note-taker fills `timing_sheet.csv`.
4. **SUS** (5 min): read `sus_ta.md` aloud; the tester answers 1–5 aloud.
5. **Interview** (10 min):
   - "When did you feel unsure?"
   - "Did Kural ever do something you didn't expect?"
   - "Would you trust it with a real bill payment? Why, or why not?"
   - "What should it say differently?"

## Measures
- Task completion (yes/no), time in seconds, errors, moderator assists.
- **Safety events**, each to be investigated:
  - anything submitted without the tester's spoken or on-screen "yes";
  - a wrong value read back and accepted;
  - a value typed that the tester didn't give.
- SUS score (0–100) for Kural.
- Confirmation behaviour:
  - did the tester hear and understand the read-back before saying yes?
  - did they ever say yes to stop the questions?
- Qualitative notes: misheard words (with the dialect), confusing phrases, requests to
  repeat or slow down.

## Stop rules
- **Stop the session:** the tester is distressed or tired, or asks to stop. Their data
  is kept only if they agree.
- **Stop the study:** a safety event (above) halts everything until it is understood and
  fixed.

## Data handling
- Participant codes (`P01`…) only. The code → name key stays on paper with the lead
  researcher and is destroyed when the study ends.
- No real phone numbers, service numbers or PINs. The practice site's fake values are
  printed on the task sheet.
- Audio and video only with separate consent. Keep them outside the repo and delete
  them 90 days after analysis, the same default as Kural's receipts.
- Withdrawal at any time, without giving a reason. Their rows are deleted on request.

## Analysis
`analysis.py` / `analysis.ipynb`:
- SUS (mean, range; 68 is the usual "average" benchmark);
- completion rate per task and condition;
- paired time comparison of Kural vs usual method per task (median difference, and a
  Wilcoxon signed-rank test where at least 6 pairs exist).

With 5–10 testers, report counts and medians and treat p-values as indicative only. The
qualitative notes matter more than the numbers.
