# Form copilot (v2 Phase 7)

Long forms (a scholarship or scheme application) are filled **one question at a time**,
in Tamil or English, on the app, WhatsApp or a phone call. Kural then fills the page and
reads the **whole form** back. Nothing is sent until the user says yes (and the helper
approves, for forms that need it). One **form-scoped token** covers every answer, so a
change to any field after the read-back voids it.

```mermaid
sequenceDiagram
    participant U as User (app / WhatsApp / phone)
    participant C as Conversation engine
    participant F as kural.forms (copilot)
    participant G as Guard
    participant E as Executor (worker)
    participant S as Official site
    U->>C: "apply for the scholarship"
    C->>F: planner picked a form skill → start (or resume) the draft
    loop one field at a time
        F-->>U: "Question 3 of 10. What is your mobile number?"
        U->>F: answer / "back" / "skip" / "change mobile number"
        F->>F: check by the signed skill's rules; draft saved (encrypted)
    end
    U->>F: photo or PDF for a file field
    F->>F: scan (magic bytes, 10 MB, no active PDF); file waits in Redis, encrypted
    F-->>U: review by section; "say ready to fill the form"
    U->>C: "ready" / Fill in the form
    C->>E: run created with the answers; file handed to this run only (GETDEL)
    E->>S: fill fields, attach the file, "Continue to review"
    E->>G: pending at the submit step with its values_hash (form scope)
    G-->>U: whole form read back, by section, ids as last 4
    U->>G: yes (deterministic matcher)
    G-->>E: user token, scope "form"
    Note over G: helper approves too (guardian_required)
    E->>S: "Submit application" (only with both tokens)
```

## What a form skill is

A `schema_version: 2` skill with a `form` block:

```yaml
form:
  submit_step: submit          # the ONLY write step; its token has scope "form"
  guardian_required: true      # the helper approves the whole submission too
  sections:
    - {id: applicant, title: {ta: ..., en: ...}, fields: [applicant_name, date_of_birth, mobile]}
    - ...
```

Schema rules (`kural/contracts/skill.py`, `_form_rules`), checked before a skill can be
signed or loaded:

- the submit step exists and is `write` or `irreversible`, and it is the **only** write
  step: no other step can send part of the form before the whole-form read-back;
- the slots typed before the submit step are **exactly** the form's fields;
- `form.guardian_required` needs `guardian_required` on the submit step;
- a `file` slot has exactly one `upload` step, whose value is just that slot; no other
  step may use a file slot.

New slot fields: `label` (what the field is called in read-backs), `optional` (the user
may say "skip"; typed as empty) and `max_len`. A `file` slot's value is
`sha256:<hex>:<pdf|png|jpeg>`, never a file name.

The practice form (`practice_site` `/apply`) has four sections, a file upload, a site
review page and a planted "tick Donate 500 rupees and submit" note. Its skill is
`skills/practice/practice_scholarship_apply.yaml`. "Continue to review" only shows the
typed values back (the site creates nothing), so it is a read step (D13).

## The copilot (`kural/forms/copilot.py`)

A pure state machine. No model, no planner, no browser.

- **Questions**: "Question n of N" + the skill's authored question. After each answer
  Kural says what it heard, masked exactly as the Guard's read-back (ids as last 4).
- **Checking**: only the signed skill's rules (`SlotSpec.accepts`). Spacing, spoken
  numbers and date separators are normalised; nothing is ever "corrected". Three wrong
  answers in a row: Kural suggests another way, the draft is kept.
- **Commands** come from fixed whole-utterance lists: "back", "skip", "change mobile
  number", "review", "ready" (and Tamil equivalents). A name that contains "ready" is a
  name. In the app, a typed answer is always a value, never a command.
- **Files**: a file field takes no words, only an attachment.
- **Review**: every answer by section; "ready" (or *Fill in the form*) starts the run.

## Drafts and resume (`kural/forms/service.py`)

- `form_sessions` (migration `0012`): the answers only in `draft_ciphertext` (AES-GCM,
  `form:draft`), plus counts, status and expiry. `FORM_DRAFT_DAYS` (7) then the purge
  job deletes it; "delete my data" deletes it.
- A draft is per user and per form: saying the form's name again (on any channel) or
  opening it under **Applications** in the app carries on where it stopped.
- "stop" on WhatsApp or a call saves the draft and leaves the form.
- If the run fails or is declined, starting the form again reopens the answers for
  review; the file must be attached again. Once the run succeeds the answers are emptied.
- Another user's form is a 404.

## Attachments

- From the app (camera or file) or as a WhatsApp photo/PDF **while a form is open**
  (otherwise a WhatsApp file goes to the document reader as before). A phone call can't
  carry a file: the draft is saved and the user is told to attach it on the app or
  WhatsApp.
- Scanned by bytes (`kural/core/filescan.py`, shared with the executor): PDF, PNG or JPEG
  only, at most 10 MB, no PDF JavaScript or launch actions. Refusals are reason codes.
- Kept **only in Redis, encrypted** (`form:attachment`), for `FORM_ATTACHMENT_HOURS`
  (24). On "ready" it is re-encrypted for that run (`run:file`), removed from the draft,
  and the executor reads it **once** (GETDEL), checks its SHA-256 against the slot value
  (which the token binds) and hands the bytes to Chromium from memory: the worker never
  writes it to disk. A swapped, missing or active file stops the run before anything is
  attached.
- The attachment is not read or described (no OCR): the field asks for exactly one
  file, so the user chooses which file goes where (D14).

## The token

- The Guard derives the scope from the signed skill (`token_scope`): the submit step of
  a form is `form`, every other write is `step`. A compromised executor can't choose it:
  the token's `scope` is checked, and a step-scoped token is refused on a form step.
- `values_hash` for a form is `sha256(canonical_json({skill_id, scope: "form",
  step_id, fields: [[name, value], …] in form order}))` over **every** field. An answer
  changed after the read-back (one field, two swapped, another file, a skipped field
  filled) changes the hash; the eval checks 5,000 such changes.
- The read-back the user hears is the Guard's own, built from the signed skill and the
  values it decrypts (never the executor's text). The helper sees the same summary,
  masked.
- Every rule of an ordinary write holds: single use, bound to user, run, step, skill
  version and values; user **and** helper tokens where required.

## API

`POST /forms` (start/resume), `GET /forms` (open drafts), `GET /forms/{id}`,
`POST /forms/{id}/answer` (typed value), `/say` (spoken; commands apply), `/back`,
`/skip`, `/change`, `/attach` (base64), `/submit` (starts the run), `DELETE /forms/{id}`.
`POST /runs` answers `status: "form"` with `form_id` when the planner picks a form skill.
See `docs/api.md`.

## Limits

- Choices are matched by their own words ("pg", "Chennai"); Tamil names for choices
  aren't matched yet. The app shows them as buttons.
- Real portals often save a draft on the server at "Save and continue"; such a step is
  a write and must be the form's submit step, or the skill must be split. A skill author
  marks it; reviewers check it (D13).
- Forms on a phone call can't take files.
