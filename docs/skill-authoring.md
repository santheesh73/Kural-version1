# Writing a skill

A skill is one task on one official website, written as fixed steps. This page is the
how-to. The field reference is [`skill-format.md`](skill-format.md). Recording,
review and publishing are in [`skill-forge.md`](skill-forge.md), and live-site rules are
in [`live-skills.md`](live-skills.md).

## Before you start
1. **Is the site allowed?** Find the organisation's own domain from its official pages,
   then read its terms and `robots.txt`. If the terms forbid automated access, stop and
   document why (as for myScheme). Record what you checked in `tos_reviewed`.
2. **Is it one task?** "Read my bill" and "pay my bill" are two skills. Payment is
   `irreversible` and needs both the user's and the helper's yes.
3. **What does the user need to hear?** Write the `speak` sentence first, in Tamil and
   then English. Every value in it must come from an `extract` or a slot.

## Steps
- Start with `goto` to a URL on an allow-listed host. Every host the skill touches goes
  in `domain_allowlist` **and** the proxy ACL (`make gen-acl`). If a host is missing, the
  skill won't load.
- Find controls the way a screen reader does:
  - `{role, name}` for buttons, links and status areas;
  - `{label}` for form fields;
  - `{placeholder}` for a field whose only name is its placeholder text;
  - `{text}` only for visible text with no better handle.

  **Never use CSS or XPath.** If a control has no accessible name, the site has an
  accessibility bug: use `{text}` and note it.
- Give each step a `post` check that proves it worked (`text_visible`, `url_matches`,
  `element_visible`). Without one, a changed site can look like success.
- Add `progress` lines to slow steps, so the user is never left in silence. Kural also
  says "still working" every 3 s.
- Mark risk honestly:
  - `read` changes nothing;
  - `write` submits something that can be undone;
  - `irreversible` covers money, final submissions and cancellations.

  The executor asks for a confirmation token on every `write` and `irreversible` step.
- PINs, OTPs and passwords are `secret: true` steps with a `secret_prompt`. They are
  never slots. An expected CAPTCHA is a `captcha` step answered by a person. **Never try
  to solve one.**

## Slots
- Use the narrowest type: `digits` with `length`, or `choice` with `choices`. Add a
  `pattern` when the site has one.
- Mark personal values `pii: true` and `speak_as: last4`. Link a `profile_field` so a
  saved value can be offered ("the number ending 9012?").
- Avoid free-text personal slots such as names or addresses: the planner can't mask them
  yet.
- Write `example_utterances` in everyday Tamil and English, with no real numbers.

## Extracts
Extracted text is read aloud to someone who can't check the page, so it is treated as
hostile:
- Use `currency`, `date` or `number` where you can. They are parsed by typed parsers.
- For `text`, always give a `pattern` that matches only the expected answers (e.g.
  `"KR-[0-9]{4}"`, `"(PASS|FAIL|RA)"`), and keep `max_len` small. Text with a URL, an
  e-mail or a long digit run is refused anyway, but a pattern also stops an attacker's
  sentence from being spoken in your voice.
- Extract from the narrowest element (`role: status` with a name), not a whole section.

## Testing
1. Run the skill against the practice site or a sanitised fixture
   (`scripts/sanitise_fixture.py` plus human review; no real personal data, ever).
2. Write unit tests in the style of `tests/unit/test_engine.py`. Every `write` or
   `irreversible` step needs tests for: no token, wrong values, replay, and (when
   irreversible) a missing guardian token.
3. Run the evals (`docs/evals.md`):
   - `python -m evals drift` shows how the skill survives common redesigns;
   - `python -m evals leak` checks that its secrets and numbers stay on the secure path.

   Add your skill to `evals/flows.py` and `evals/drift_fuzzer/suite.py` when it has a
   fixture.
4. Submit it as a draft from the admin app. A **different** admin reviews and approves;
   the API signs it. Never sign from the worker, repair or the Forge, and never sign
   `skills/live/` drafts from disk.

## Checklist
- [ ] Official domain verified; terms and robots reviewed and recorded.
- [ ] Hosts in `domain_allowlist` and the proxy ACL.
- [ ] Semantic locators only; `post` check on every navigation and submit.
- [ ] Risks marked; secrets and CAPTCHAs as their own steps.
- [ ] PII slots `speak_as: last4`; no free-text personal slots.
- [ ] Every `text` extract has a `pattern`.
- [ ] Bilingual strings, Tamil first; `on_failure` says what to do next.
- [ ] Token tests for every write/irreversible step.
- [ ] Drift and leak evals pass.
