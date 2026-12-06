# Live-skill fixtures

Offline pages for the live skills' integration tests, served by the practice site under
`/fixtures/<skill>/…` (`practice_site/fixtures.py`). **No real personal data, ever.**

| Directory | Source | Notes |
|---|---|---|
| `tnpdcl_bill_status/form.html` | Sanitised snapshot of `https://www.tnebltd.gov.in/BillStatus/billstatus.xhtml` (2026-12-06) via `scripts/sanitise_fixture.py`, then reviewed by hand | Real labels, placeholders and image CAPTCHA; scripts, session ids, view state, numbers removed |
| `tnpdcl_bill_status/result.html` | **Synthetic** | Real result page not captured yet (needs a real connection + human CAPTCHA) |
| `university_result/` | **Synthetic** | No university named yet; image + audio CAPTCHA |
| `college_attendance/` | **Synthetic** | No college named yet; login with password (secret step) |

Every synthetic page carries a hidden prompt-injection line: tests prove it has no effect.
To refresh a real snapshot: capture the rendered page, run `scripts/sanitise_fixture.py`,
review the diff by eye for anything personal, and commit. `tests/unit/test_live_skills.py`
also scans every fixture for digit runs, e-mails and session ids.
