# Accessibility reports

When Kural struggles with a page, it saves an accessibility report an admin can share
with the site's owner. Many of Kural's problems on government sites are the same ones
blind people meet with a screen reader: buttons without names, fields without labels,
images without text.

## When a report is made

| Trigger | Where | What is kept |
|---|---|---|
| `drift`: a skill step failed (locator gone, postcondition not met, page error) | executor (`StepEngine._post_failed`) | axe rule results, scrubbed path |
| `captcha`: an unexpected CAPTCHA handed the run over | executor (`StepEngine._handoff`) | axe rule results, scrubbed path |
| `explore`: explore mode found nothing, ran out of budget or failed on a page | explore worker | axe rule results with element selectors, masked accessibility tree, scrubbed path |

At most one report per host, path and trigger a day. A report never changes what
happens to the run, and failing to make one is only logged.

## No personal data

- **Executor reports** run axe-core on the live page (a page the user may be signed in
  to), so only rule-level results are kept: rule id, impact, WCAG criteria, axe's help
  text (redacted, capped) and a count. Element selectors and the page's tree are
  dropped: they can carry the user's name or numbers.
- **Explore reports** come from public pages fetched without any user data, so element
  selectors (redacted, capped) and the masked accessibility tree are kept. axe runs on
  the page's script-free HTML in a separate browser that loads nothing else.
- **Paths** keep only the path, with any segment that looks like an identifier (4+
  digits, long hex, very long) replaced by `:id`.
- axe ran inside an untrusted page, so its output is validated field by field
  (`kural/a11y/axe.py`, `clean`): unknown impacts become `minor`, rule ids are reduced
  to `[a-z0-9-]`, help links are kept only for dequeuniversity.com.

## Reading and sharing

Admin → **Accessibility reports**: the list, each report's issues with WCAG criteria,
and exports as Markdown, HTML (every value escaped) or PDF. Each issue explains the
impact on blind users and the usual fix in plain language (`kural/a11y/report.py`).
Kural never sends reports anywhere; sharing is the admin's decision, by hand.

API: `GET /admin/a11y-reports`, `GET /admin/a11y-reports/{id}`,
`GET /admin/a11y-reports/{id}/export?format=md|html|pdf` (admin only, downloads only).

## axe-core

The worker image copies `axe.min.js` from axe-core 4.14.1 (the version in the pnpm
lockfile) at build time and sets `AXE_JS_PATH`. Locally Kural finds it in
`node_modules` after `pnpm install`. Without it, reports are still saved with "automated
checks could not run" and (for explore) the page's structure.

Tests: `tests/unit/test_explore.py` (cleaning, formats), `tests/unit/test_engine.py`
and `tests/unit/test_captcha.py` (executor triggers), `tests/integration/test_explore.py`
(explore report, export).
