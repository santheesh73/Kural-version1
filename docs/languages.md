# Languages (v2)

Kural speaks **Tamil** and **English** today. **Malayalam, Telugu and Kannada** are built
in but **blocked** until native speakers review them. This page explains why, what
"reviewed" means, and how a language is switched on.

## The rule

> Never ship an unreviewed translation of confirmation or read-back text.

What a user hears before saying "yes" decides what Kural submits on their behalf. A
mistranslated read-back ("ending in 9012" said with the wrong digit word) or
confirmation ("I have not submitted anything" said as "I have submitted") could make
someone agree to the wrong thing. So the rule is enforced **in code**, not by
convention:

| Mechanism | Where | Effect |
|---|---|---|
| Review status on every entry | `kural/core/translations/{ml,te,kn}.json` | Each message, the read-back phrase, the digit words, the currency words and the yes/no lists is `pending_review` or `reviewed` |
| Availability | `kural.core.languages.is_available` | A language is available only when **every critical item** is reviewed: all `confirm.*`, `guardian.*`, `captcha.*` and `run.*` messages, the saved-number offer, the channel safety messages, consent and deletion messages, the read-back phrase, digits, currency words and yes/no words |
| Text lookup | `kural.core.languages.text` | Raises `TranslationUnavailableError` for an unreviewed language. In an available language, a missing or unreviewed non-critical string falls back to English, never to a draft |
| Read-backs | `kural.guard.readback` | Digit words and the "last four digits" phrase come only from a reviewed catalogue, otherwise the function raises |
| Confirm matcher | `kural.guard.confirm` | Yes words only from available languages. **No** words from every catalogue, reviewed or not: an extra way to decline can only make Kural do less |
| Transcripts | `kural.voice.normalise` | Native numerals (൧, ౧, ೧) always become digits, since they are unambiguous. Number *words* only for reviewed languages |
| Conversations | `kural.conversation.session` | Text in an unreviewed script, or "speak in Malayalam", gets "Malayalam isn't ready yet; we can talk in Tamil or English", **without** calling the planner |
| Preference | `PUT /me/lang` | `409` for an unavailable language; `GET /me/languages` lists all five with `available` |
| PWA | Settings | All five are shown; ml/te/kn are disabled and marked "coming soon, after review by native speakers" |
| Skills | schema v2 `languages`, multilingual `speak`/`on_failure` | A skill can list ml/te/kn only with text for each, and is signed only after the two-person review |

## Status today

| Language | Strings drafted | Critical items awaiting review | Available |
|---|---|---|---|
| Malayalam (ml) | 18 messages, read-back phrase, digits, currency, yes/no | 37 | no |
| Telugu (te) | same | 37 | no |
| Kannada (kn) | same | 37 | no |

The count comes from `kural.core.languages.missing_reviews` and is reported by
`make eval` (`languages` suite). It includes critical messages that have no draft yet
(the CAPTCHA and helper-pairing messages).

## Switching a language on

1. Native speakers review each item on the admin app's **Translations** screen
   (`kural/forge/translations.py`, see `docs/forge-community.md`). An admin first gives
   them the reviewer role with that language. Approvals are bound to the SHA-256 of the
   exact text; critical items need 2 reviewers, others 1; any rejection blocks; nobody
   approves their own suggested text.
2. A maintainer exports the result and runs `scripts/apply_translation_reviews.py`,
   which writes `status: "reviewed"` with a `review: {by, sha}` record, and the
   catalogue is committed. `check_catalogue` (and its unit test) refuses a reviewed mark
   without the record for that exact text, so nobody can edit statuses by hand.
3. `make eval` (`languages`) must still show **0 false yes**, with the yes/no lists in
   use.
4. The language becomes available everywhere at once: PWA picker, `PUT /me/lang`, the
   confirm matcher, read-backs and channels.

## Detection and override

- **Per turn**: `detect_script` counts letters per Unicode block (Tamil, Malayalam,
  Telugu, Kannada). Latin text never decides, because Tamil is often typed in Latin
  letters.
- **Override**: a short, whole-utterance request ("speak in English", "தமிழ் பேசு",
  "తెలుగు") switches language and locks it, so detection no longer changes it. A
  language name inside a longer request ("play Malayalam songs") is not a switch.
- **Preference**: `users.lang` (`PUT /me/lang`), reviewed languages only.

## Skills (schema v2)

`schema_version: 2` adds `languages`, multilingual `speak`/`on_failure` (`ml`, `te`,
`kn` optional), `reminder_hints`, `contributors`, `reviewers`, `test_fixtures`, `form`
and `explore_origin`. v1 skills load unchanged. Every v2 field has a default, and the
signature covers the YAML as written, so nothing needs re-signing.
`kural.skills.schema.upgrade_to_v2` turns a v1 document into an equivalent v2 one when a
skill is next edited. Skill translations are drafted into `skill_translations` (migration
`0008`) and reviewed in the Forge.

## Evals

`make eval` → `languages`: 303 text lines (101 per language, in
`evals/languages/{ml,te,kn}.jsonl`, built by `build_manifests.py`; recordings never go in
git). Pass bar:
- **0 false yes**, both with the shipped word lists and with the drafts as if
  approved, so reviewers see the drafts' precision and recall before approving;
- 100% script detection;
- 100% of tasks in an unreviewed language stopped before the planner;
- 100% native numerals.

Romanised typed words such as "illa" are reported, not gated. Spoken input passes
through the transcript normaliser first.

## Known limits

- Amounts in ml/te/kn are said digit by digit (with reviewed currency words). Native
  cardinal numbers need their own review.
- The drafts are machine-written. Malayalam, Telugu and Kannada need **native
  reviewers** before any of them can be used (D5 in [v2-plan.md](v2-plan.md)).
