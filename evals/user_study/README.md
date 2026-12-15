# Kural user-study kit

For a small, moderated study with **5–10 testers** who are blind, have low vision or are
elderly. It compares Kural with the tester's usual way of doing the same task: their
screen reader alone, or a family member's help.

Everything runs against the **practice site**. No real accounts, payments or personal
data are used, and nothing is recorded unless the tester agrees to it separately.

| File | Use |
|---|---|
| [`protocol.md`](protocol.md) | Who, how, session plan, measures, data handling, stop rules |
| [`consent_script.md`](consent_script.md) | Read aloud before anything else (Tamil first, then English) |
| [`task_sheet.md`](task_sheet.md) | The five tasks, success criteria, what the moderator notes |
| [`sus_ta.md`](sus_ta.md) | System Usability Scale in Tamil and English, read aloud |
| [`timing_sheet.csv`](timing_sheet.csv) | One row per participant × condition × task |
| [`analysis.py`](analysis.py), [`analysis.ipynb`](analysis.ipynb) | SUS scores, completion rates, Kural vs screen-reader timings; v2: per-channel timings and trust means |
| [`protocol_v2.md`](protocol_v2.md) | v2: phone-only and WhatsApp-only testers |
| [`task_sheet_v2.md`](task_sheet_v2.md) | v2: the tasks on a call and on WhatsApp |
| [`trust_questions.md`](trust_questions.md) | v2: six trust questions, Tamil and English |

Filled-in sheets are **research data, not code**: keep them outside this repository
(use the same location as the dialect recordings, `KURAL_DIALECT_AUDIO`'s parent), with
participant codes (`P01`…) instead of names.
