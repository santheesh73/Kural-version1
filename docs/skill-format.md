# Skill format

A skill is one task on one website, compiled into fixed steps. Schema:
`kural/contracts/skill.py` (`Skill`). Files live in `skills/**/<id>.yaml`; the signature
`<id>.sig` is produced by `scripts/sign_skill.py` (`make sign-skills`).

## Top level
| Field | Type | Rules |
|---|---|---|
| `id` | `^[a-z][a-z0-9_]{2,63}$` | unique |
| `version` | int ≥ 1 | bump on every change (tokens bind to it) |
| `title` | `{ta, en}` | spoken in read-backs |
| `description` | `{ta, en}` | shown to the planner catalogue and the admin |
| `example_utterances` | `{ta: [..], en: [..]}` | planner few-shot hints (no PII) |
| `official_domains` | list[hostname] | the real service's own domains (scam shield + admin review) |
| `tos_reviewed` | `{url, reviewed_on, notes}` | **required**: every skill records its ToS review |
| `requires_login` | bool | default false |
| `domain_allowlist` | list[hostname] | every `goto` host must be here; must be in the proxy ACL |
| `slots` | name → SlotSpec | |
| `steps` | list[Step] (≥1) | ordered, unique `id`s |
| `extract` | name → `{locator, type: currency\|date\|text\|number, pattern?, max_len?}` | `pattern` (full-match regex, ≤ 100 chars) and `max_len` (1–200, default 60) only for `text`. Text is refused when empty, too long, or holding a URL, an e-mail or (without a pattern) a 6+ digit run; give every text extract a `pattern` naming exactly what may be read out |
| `speak` | `{ta, en}` templates | may only reference `extract` names and slot names |
| `on_failure` | `{ta, en}` plain text | spoken when the run fails/blocks (no templates: internal reasons are never read out) |
Unknown fields are rejected everywhere (`extra="forbid"`).

## SlotSpec
`type: digits|text|date|choice|enum`, `length?`, `pattern?` (full-match regex),
`choices?` (required for choice/enum), `pii: bool`, `speak_as: full|last4|digits`,
`profile_field?`, `ask: {ta, en}` (the one clarifying question for this slot).

Resolution (`kural/profile/service.py`, the only code that decrypts profile fields):
the run's own slot value first, then the saved profile value when `profile_field` is
set; otherwise the run fails closed. Every resolved value must pass `accepts()` (length,
digits, choices, pattern) before it is typed. The planner sees slot *specs* only (type,
length, choices, the English `ask`, "may come from saved profile"), never profile
values; the dialog offers a saved value by its last 4 and asks with the slot's `ask`
otherwise (`docs/planner.md`). A `pii` slot may not be `speak_as: full`.

## Step
`id`, `action: goto|fill|click|select|check|wait_for|extract|download|captcha`, `url?`
(goto only), `locator?` (required for fill/click/select/check/extract/download/captcha),
`value?` (template: `{slot_name}` only — no attribute access, format specs or conversions),
`risk: read|write|irreversible`, `lookup: bool` (read clicks only), `secret: bool`, `guardian_required: bool`,
`progress?: {ta, en}` (spoken while the step runs), `post?` `{url_matches?,
text_visible?, element_visible?, download_present?}`, `timeout_ms` (100–120000),
`extract_as?` (extract steps), `secret_prompt?: {ta, en}` + `input_kind: numeric|text`
(secret steps only: what Kural asks for and which keypad the PWA shows),
`captcha?: {image?: Locator, audio?: Locator}` (captcha steps only; at least one).

Action semantics:
- `check` ticks a checkbox/radio found by a semantic locator.
- `download` clicks the locator and expects a file. The worker saves it under a random
  name in a per-run temp dir (the site's file name is ignored), scans it (magic bytes:
  PDF/PNG/JPEG only, ≤ 10 MB, PDFs with `/JavaScript` or `/Launch` refused), stores it
  encrypted for 15 minutes and emits `download.ready`; the API adds a 5-minute signed
  link. A rejected file blocks the run. Use `post: {download_present: true}`.
- `progress` is spoken when the step starts; any step that runs longer than 3 s also
  produces "still working" every 3 s.
- `captcha` marks a CAPTCHA the skill *expects* (live skills, `docs/live-skills.md`).
  `locator` is the answer field. `captcha.image` is the challenge picture: it is captured
  as that element only. `captcha.audio` is the site's own "play audio" control; the
  audio it fetches is kept.
  - Kural pauses and emits `captcha.required` with signed links to the media. A human
    (the user, or their helper via a secret link) answers through the secret channel,
    and Kural types the answer.
  - The answer is handled exactly like a secret.
  - Captcha steps must be `read`, with no `value` and no `secret` flag.
  - No answer within `CAPTCHA_TIMEOUT_S` (180 s) ends the run with `captcha_unanswered`;
    nothing is submitted.
- After every `goto`/`click` the page is checked for a CAPTCHA (known challenge frames,
  accessible names or placeholders such as "I'm not a robot" or "Enter Captcha"). If one
  is found and no `captcha` step follows, the run stops with `handoff.required`.
  - This covers a second challenge after a wrong answer.
  - Kural never solves, retries or bypasses one.
  - Exception: right after a human has answered, a result page that still shows the
    answered form passes if the step's `post` holds.

Rules (enforced + tested in `tests/unit/test_skill_schema.py`):
- `goto` URL must be http(s) and its host in `domain_allowlist`.
- **Locators are semantic only**: exactly one of `{role, name}`, `{label}`, `{text}`,
  `{placeholder}`.
  Anything that smells like CSS/XPath (`#id`, `.class`, `//`, `[attr]`, `css=`, `>>`…) is rejected.
- `secret: true` ⇒ `action: fill` and **no** `value` (the value only comes from the
  one-time secret channel).
- `write` steps require a user token; `irreversible` steps require user **and** guardian.
  The token is bound to `values_hash` of everything typed so far in the run.
- `irreversible` ⇒ `guardian_required: true`; `guardian_required` is invalid on `read` steps.

## Annotated example
```yaml
id: practice_submit_request
version: 1
title: {ta: "சேவை கோரிக்கை சமர்ப்பிப்பு (பயிற்சி)", en: "Submit service request (practice)"}
domain_allowlist: [practice.kural.local]          # also emitted into the Squid ACL
slots:
  service_number: {type: digits, length: 12, pii: true, speak_as: last4, source: profile}
  request_type: {type: choice, choices: [meter_check, name_change, new_connection], source: user}
steps:
  - {id: open_form, action: goto, url: "http://practice.kural.local:8081/request",
     post: {text_visible: "Request type"}}          # post-condition: detects site drift
  - {id: enter_service, action: fill, locator: {label: "Service number"}, value: "{service_number}"}
  - {id: choose_type, action: select, locator: {label: "Request type"}, value: "{request_type}"}
  - {id: enter_pin, action: fill, locator: {label: "PIN"}, secret: true}   # one-time secret
  - {id: submit, action: click, locator: {role: button, name: "Submit request"},
     risk: write, post: {text_visible: "Request submitted"}}               # token required
  - {id: read_ref, action: extract, locator: {role: status, name: "Reference"}, extract_as: reference}
extract:
  reference: {locator: {role: status, name: "Reference"}, type: text}
speak:
  ta: "உங்கள் கோரிக்கை சமர்ப்பிக்கப்பட்டது. குறிப்பு எண் {reference}."
  en: "Your request was submitted. Reference {reference}."
```

## Publishing
Repository skills (practice/live): write YAML → `make sign-skills` (validates, then
signs) → `make gen-acl` → `make seed` (dev) publishes them.

Skills made or fixed in the admin app (Skill Forge, repair, uploaded versions) go
through two-person review and are signed by the API: see `docs/skill-forge.md`.

Either way the executor re-verifies signature + status + ACL on **every** run.

## Risk is checked against the target (K-05)

The schema does not trust the `risk` label. A click or tick whose own words pay, delete,
confirm, cancel, apply, book, register (and the Tamil equivalents) cannot be `risk: read`.
A click named like a submit button (submit, send, save, continue, next…) can be `risk:
read` only when the author also writes `lookup: true` ("this only runs a read-only
lookup"); the Forge review shows every such step. "Sign in" is a login and is not caught.
