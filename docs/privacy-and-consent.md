# Privacy and consent

Kural handles sensitive things for people who may not be able to check what a screen
says: their voice, service numbers, phone numbers, PINs and OTPs, and what they did on
government and utility sites. This page says what is collected, why, where it goes, for
how long, and how a user gets it removed. It follows the spirit of India's Digital
Personal Data Protection Act, 2023 (notice, consent, purpose limitation, minimisation,
erasure, grievance). It is an engineering description, **not legal advice**: an
operator must have it reviewed before offering Kural to the public.

## Consent
- Before any run, the user sees and can hear a short notice (`kural/consent/service.py`,
  Tamil first). They agree with a button, by typing "yes"/"ஆம்", or by saying it (STT
  confidence ≥ 0.8). "Not now" signs them out. Nothing runs without current consent:
  `POST /runs` answers `consent_required` and the planner is never called.
- Consent is **per notice version**. When the notice text changes, `CURRENT_VERSION` is
  bumped and everyone is asked again. Consent can only be recorded for the version that
  was shown.
- **Withdrawal** is one tap in *Data & privacy* (or `POST /me/consent/withdraw`). It is
  never behind re-authentication, takes effect at once, and stops new runs.
- A **helper** (guardian) is added only with the user's spoken or typed agreement and the
  helper's own OTP. The user is told of every helper action and can remove the helper by
  voice.
- The user-study kit (`evals/user_study/consent_script.md`) and the dialect recordings
  (`evals/dialect_set/CONSENT.md`) have their own consent scripts, read aloud in Tamil
  first, separate from product consent.

## What is collected, and where it goes

| Data | Why | Stored | Shown / sent |
|---|---|---|---|
| Voice audio | To understand the request | **Never**: held in memory for one utterance | Only to the configured STT provider |
| Transcript | To plan | Never logged or stored | Normalised, then personal numbers replaced by placeholders before the planner (and any LLM) sees it |
| Saved details (service number, phone…) | So the user needn't repeat them | Encrypted per user (envelope encryption) | Only the **last 4 digits** are ever shown or spoken |
| Slots for one run | To fill the website form | Encrypted on the run row | Typed into the official site only |
| Secrets (PIN, OTP, password, CAPTCHA answer) | One step of one run | Redis, encrypted, **30 s**, read once (GETDEL) | Typed into the site; never logged, stored, audited or spoken |
| Receipt (what was done, masked values) | So the user can check later | Encrypted, **90 days** (`RECEIPT_RETENTION_DAYS`) | To the user (and, masked, to their helper for an approval) |
| Downloaded files | To give the user the document | Encrypted, **15 minutes**, then purged | Signed 5-minute download link |
| Audit log | Tamper-evident trail | Hash-chained, kept | Holds **no personal data** by construction (ids, step names, hashes) |
| Account (passkeys, devices, sessions) | Sign-in | Until removed; refresh tokens 30 days | — |
| Documents (PDFs, photos) | To read out a bill, result or letter | The file **never**: parsed in memory and dropped. The fields found (amounts, dates, ids) are encrypted, **7 days** (`DOCUMENT_RETENTION_DAYS`) | Ids shown and spoken as the **last 4** only; nothing goes to the planner or any model |
| Reminders | To remind the user of a due date they agreed to | What is due (a document kind or skill title), the date, channel, status and **how the user agreed**, until done or cancelled; no amounts or account numbers | Sent only to the user, by web push or WhatsApp; no link, ever |
| Safe word | So the user can tell a real Kural reminder from a fake | HMAC (to check) and encrypted (to say it), until changed or deleted | Said at the start of each reminder; never logged, audited or shown by the API |
| Reminder addresses | Where to send reminders | Encrypted push subscription; the WhatsApp number **encrypted**, only after the user said yes on WhatsApp (D11), and forgotten if they unlink it | — |
| Form drafts | To fill a long form over several sittings or channels | The answers **encrypted** (`form:draft`), **7 days** (`FORM_DRAFT_DAYS`), emptied when sent or discarded; kept after a failed or declined run so it can be reviewed and sent again | Shown and read back masked (ids as last 4); sent only to the official site, after the whole-form read-back and the user's (and helper's) yes |
| Form attachments | The file a form asks for (e.g. an income certificate) | **Only in Redis, encrypted**, at most `FORM_ATTACHMENT_HOURS` (24), then gone; read once by the run (never written to disk) | Not read, described or sent to any model; only to the official site at the form's upload step |
| Explore runs | To read an official site for the user when no skill exists | The site, registry topic words (never the user's words), page paths and link texts followed (public), facts with ids masked to last 4, refused request count; deleted by "delete my data" | Admins see them without the user |
| Accessibility reports | To tell a site's owner what made the page hard to use | Rule-level axe results and a path with ids replaced; for explore pages also redacted selectors and the masked page structure. No user data | Admins; shared by hand only |
| Forge membership | To let volunteers submit, review and sign skills | Handle (shown instead of a name), roles and review languages; deleted by "delete my data" | Shown to admins; reviewers and authors see only handles |
| Forge submissions and reviews | To review and publish a community skill | Skill YAML, synthetic fixture pages and **fake** test values (scanned for personal data; findings kept as kind + last 4), verdicts, checklists, minutes; kept with the skill's history | Test values never shown back, only their names; fixtures served as plain text |
| Skill reports | To find and pull a skill that misbehaves | Skill id, version, a **fixed** reason (no free text); the reporter is removed by "delete my data" | Maintainers only |
| Drift snapshots (repair) | Fix a skill when a site changes | Values and numbers masked at capture; admins only | Never sent to the planner |

Logs carry no secrets or full personal numbers. The code never writes them, and the
redaction filter is a backstop. The `leak` eval and the integration canary test check
both (`docs/evals.md`).

## Providers
Speech (STT/TTS), the LLM planner and WhatsApp are third parties. Only the API process
talks to them, and each sees only what it needs:
- STT gets audio. TTS gets the sentence to speak: already masked, last 4 digits only.
- The LLM gets the transcript with numbers replaced by placeholders, plus the skill
  catalogue. It never sees page text. Personal names and street addresses in free text
  are **not** detected yet (see `docs/threat-model.md`), so skills avoid free-text
  personal slots.
- WhatsApp gets the helper's number and a template with masked values.

Before turning on a real provider, the operator must:
1. Choose an account or plan where requests are **not retained beyond processing and not
   used for training**, get that in writing, and record it next to the provider key.
2. Prefer providers that process data in India where one is available.
3. List each provider in the published privacy notice.

The repository ships with offline fakes for all of them (`*_PROVIDER=fake`). CI never
sends anything to a provider.

With `KURAL_PROFILE=local` (`docs/local-mode.md`) there are no third-party processors at
all: speech, the planner and OCR run on the operator's own machine, start-up fails if any
cloud provider is configured, and provider calls to public hosts are refused before they
connect. Helper approvals and reminders then can't be delivered (push and WhatsApp are
cloud services).

## Erasure
*Data & privacy → Delete my data* (re-authentication, confirm dialog, focus starts on
Cancel), or `POST /me/delete`:
1. At once: consent is withdrawn, active runs are cancelled, and every session is
   signed out.
2. The worker then erases profile values, passkeys, devices, sessions, helpers and their
   requests, receipts, files, documents and their fields, reminders, reminder settings
   and the safe word, form drafts, explore runs, Forge membership (handle, roles, languages), the
   reporter on skill reports, consent rows, OTP attempts, and the encrypted slots of past
   runs (`kural/consent/deletion.py`). Community submissions and reviews stay with the
   skill's history but show no handle once the membership is gone.
3. A tombstone user row and PII-free run rows remain, so the hash-chained audit log
   stays verifiable.

Receipts, files and documents also expire on their own (above); a periodic task purges them.

## Access and correction
The user can hear or see their saved details (last 4 digits), devices, helper and
consent state at any time, and change or remove them (changes need recent
re-authentication). Their receipts list every run and what was submitted.

## Children and other people's data
Kural is for adults acting for themselves. A helper acts only with the user's approval.
Skills never ask for another person's details.

## Research data
Dialect recordings and user-study sheets are research data. They are kept **outside the
repository** under participant codes, never with names, and deleted on request
(`evals/dialect_set/README.md`, `evals/user_study/protocol.md`).

## Open items
- A grievance contact and a published privacy notice are needed before any public use.
- Provider agreements (retention and training) are not in place: no provider keys yet.
- The OTP channel is undecided (only a fake sender exists).
