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
| `domain_allowlist` | list[hostname] | every `goto` host must be here; must be in the proxy ACL |
| `slots` | name → SlotSpec | |
| `steps` | list[Step] (≥1) | ordered, unique `id`s |
| `extract` | name → `{locator, type: currency\|date\|text\|number}` | |
| `speak` | `{ta, en}` templates | may only reference `extract` names and slot names |
Unknown fields are rejected everywhere (`extra="forbid"`).

## SlotSpec
`type: digits|text|date|choice`, `length?`, `pii: bool`, `speak_as: full|last4|digits`,
`source: user|profile`, `choices?`. **Profile** slots come from the user's encrypted
profile and are never shown to the planner. A PII profile slot may not be `speak_as: full`.

## Step
`id`, `action: goto|fill|click|select|wait_for|extract`, `url?` (goto only), `locator?`,
`value?` (template: `{slot_name}` only — no attribute access, format specs or conversions),
`risk: read|write|irreversible`, `secret: bool`, `post?` `{url_matches?, text_visible?,
element_visible?}`, `timeout_ms` (100–120000), `extract_as?` (extract steps).

Rules (enforced + tested in `tests/unit/test_skill_schema.py`):
- `goto` URL must be http(s) and its host in `domain_allowlist`.
- **Locators are semantic only**: exactly one of `{role, name}`, `{label}`, `{text}`.
  Anything that smells like CSS/XPath (`#id`, `.class`, `//`, `[attr]`, `css=`, `>>`…) is rejected.
- `secret: true` ⇒ `action: fill` and **no** `value` (the value only comes from the
  one-time secret channel).
- `write` steps require a user token; `irreversible` steps require user **and** guardian.
  The token is bound to `values_hash` of everything typed so far in the run.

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
1. Write YAML → `make sign-skills` (validates, then signs) → `make gen-acl`.
2. `make seed` (dev) publishes into the `skills` table with status `published`.
3. The executor re-verifies signature + status + ACL on **every** run.
