# Community Skill Forge

Volunteers (for example a college NSS unit) can record and submit skills, review other
people's skills, and review Malayalam, Telugu and Kannada text. Kural still runs only
**signed, published** skills. No volunteer can publish alone, and the API enforces
every rule below, whatever the admin app shows.

- Code: `kural/forge/{community,sandbox,pii,risk,roles,translations}.py`,
  `kural/api/routers/forge.py`, migration `0013_forge_community`.
- Admin app: **Community**, **Translations**, **Reports** and **Members** screens.
- PWA: "Report a problem with this task" under a finished run.

## Roles

| Role | Can | Cannot |
|---|---|---|
| contributor | submit a skill with test pages, withdraw it, see only their own submissions, download their volunteer hours | review, sign, see other people's submissions |
| reviewer | everything above; review others' submissions against the checklist; review translations in the languages an admin gave them | review their own submission; sign |
| maintainer | everything above; sign and publish an approved submission; pull a skill at once; resolve reports; export reviewed translations | sign their own submission |
| admin (`users.is_admin`) | add members and set their roles and review languages | — |

Roles are read from the database on **every request**, so removing a role takes effect
at once. Changing roles, reviewing, withdrawing and pulling need a recent sign-in check
(`reauth_required`); signing needs a **passkey** check in the last 5 minutes
(`stepup_required`, `STEPUP_WINDOW_S`). An SMS code never counts for signing.

## How a skill gets published

```mermaid
sequenceDiagram
  participant C as Contributor
  participant API
  participant S as Sandbox worker (forge queue)
  participant R as Reviewer (not the author)
  participant M as Maintainer (not the author)
  C->>API: POST /forge/submissions {yaml, test pages, fake test values}
  API->>API: parse + schema, risk summary, PII scan (pages and values)
  alt personal data found
    API-->>C: pii_found (last 4 only); fix and submit again
  else clean
    API->>S: run on the test pages only
    S-->>API: report (outcome, values read, hosts it tried, drift 0–9)
    API-->>R: in_review (or test_failed)
  end
  R->>API: review: verdict + all 6 checklist items
  M->>API: sign {approve_hosts} + passkey step-up
  API->>API: kural.skills.publishing.approve (signs server-side)
```

1. **Submit.** YAML, at least one test page, fake slot values and fake secrets for the
   sandbox, a note and the minutes spent. Up to 10 a day. One open submission per
   skill: another author's open one blocks yours, and your own older one is withdrawn.
   The `reviewers` field must be empty: the server records the reviewers.
2. **PII scan** (`kural/forge/pii.py`). It checks the YAML, every page (text, comments
   and attribute values) and the test values for Aadhaar numbers (Verhoeff check),
   mobile numbers, long digit runs, PAN, IFSC, vehicle numbers, e-mail addresses and
   session tokens. Documented fakes (`9876543210`, `123456789012`, …) and
   `example.*`/`.test` addresses pass. A finding blocks review and signing; it is
   stored and shown only as its kind, where it was and its last 4 characters.
3. **Sandbox** (`kural/forge/sandbox.py`, worker queue `forge`, compose service
   `forge-sandbox`). The unsigned draft runs only on its own test pages, served from
   memory. Every other host is aborted and recorded, and DNS resolves nothing. It has
   no proxy, no keys and no database for the run. Write steps meet a verifier whose
   private key was thrown away, so they **always stop before writing**. The report
   says whether the write target was found. Then nine drift mutations run (the drift
   fuzzer's), and the report counts how many the skill survives.
4. **Review.** A reviewer who is not the author reads the diff, the risk summary and
   the sandbox report, then ticks every item before approving:

   | Checklist item | Meaning |
   |---|---|
   | `tos_read` | The site's terms allow this kind of automation |
   | `official_domain` | Every host is the official site |
   | `no_personal_data` | Pages and test values are made up |
   | `read_back_clear` | The confirmation says exactly what will be sent |
   | `tamil_checked` | The Tamil text is natural and correct |
   | `sandbox_checked` | The sandbox report and drift results were read |

   "Ask for changes" keeps it open; "Reject" closes the draft.
5. **Sign.** A maintainer who is not the author signs. That needs an approving review
   from a non-author, a clean PII scan, a passing sandbox run, a fresh passkey, and the
   maintainer naming **exactly** the hosts this version adds (`approve_hosts`). Signing
   goes through `kural.skills.publishing.approve` (with solo review never allowed), so
   the proxy ACL check and the signature are the same as for admin drafts. A Forge
   draft cannot be approved on the old admin review screen (409).

The **risk summary** (`kural/forge/risk.py`) flags hosts added or removed, new or
changed write steps, helper approval dropped (a step or the form), secret steps added
or removed, `text` extracts whose pattern is new or changed, and personal slots spoken
in full.

## Reports and pulling a skill

- Any signed-in user can report a published skill from the run screen with a **fixed
  reason** (said something wrong, did something unsafe, didn't work, other). No free
  text is accepted, since it could carry personal data. Up to 10 reports a day.
- Maintainers see reports on the **Reports** screen and mark them fixed or dismissed.
- **Pull** retires every published version of a skill at once and resolves its open
  reports as pulled. Run `make gen-acl` afterwards so the proxy drops hosts no skill
  uses any more.

## Translation review

Malayalam, Telugu and Kannada text ships blocked (see `docs/languages.md`). Reviewers
whose member record lists the language review it on the **Translations** screen:

- An approval is bound to the SHA-256 of the exact text. If the text changes, the
  approval no longer counts.
- Critical entries (the items `docs/languages.md` lists: yes/no words, digits,
  currency, the read-back phrase, and the confirmation, helper, CAPTCHA, run, consent
  and channel safety messages) need **2** reviewers; others need 1. Any rejection blocks
  the text.
- A reviewer can suggest better text. Others must approve it; nobody approves their
  own suggestion.
- A maintainer exports the result (`GET /forge/translations/{lang}/export`) and runs:

  ```bash
  python scripts/apply_translation_reviews.py ml ml.reviewed.json
  ```

  The script writes `status: "reviewed"` with a `review: {by, sha}` record.
  `check_catalogue` refuses any reviewed mark without that record for that exact text,
  and refuses a yes word that is also a no word.

## Reputation and volunteer hours

`GET /forge/me` shows how many skills you submitted and how many were accepted, how many
reviews you did, and how often your review matched the final outcome. Minutes count
only when a reviewer confirms them. `GET /forge/me/hours.csv` downloads them for an
NSS or volunteer certificate, under your handle, never your name.

## Contributor guide — பங்களிப்பாளர் வழிகாட்டி

**தமிழ்**

1. நிர்வாகி உங்களை உறுப்பினராகச் சேர்ப்பார். உங்கள் பெயருக்குப் பதிலாக ஒரு
   புனைபெயர் (handle) மட்டுமே காட்டப்படும்.
2. அதிகாரப்பூர்வ இணையதளத்தில் மட்டுமே பதிவு செய்யுங்கள். தளத்தின் விதிமுறைகள்
   தானியங்கிப் பயன்பாட்டை அனுமதிக்கின்றனவா என்று முதலில் பாருங்கள்.
3. `scripts/forge_record.py` மூலம் பதிவு செய்யுங்கள். நீங்கள் தட்டச்சு செய்யும்
   மதிப்புகள் பதிவாகாது.
4. சோதனைப் பக்கங்களை `scripts/sanitise_fixture.py` மூலம் சுத்தம் செய்யுங்கள்.
   உண்மையான ஆதார், கைபேசி எண், பெயர், முகவரி எதுவும் இருக்கக் கூடாது. கற்பனை
   மதிப்புகளை மட்டும் பயன்படுத்துங்கள் (உதா: 9876543210).
5. Community திரையில் YAML, சோதனைப் பக்கங்கள், கற்பனை சோதனை மதிப்புகள், நீங்கள்
   செலவழித்த நிமிடங்கள் ஆகியவற்றை அனுப்புங்கள்.
6. தனிப்பட்ட தகவல் கண்டறியப்பட்டால், அதைச் சரிசெய்து மீண்டும் அனுப்புங்கள்.
   இல்லையெனில் அது ஒரு மூடிய சோதனைச் சூழலில் இயக்கப்படும்.
7. வேறொரு மதிப்பாய்வாளர் சரிபார்ப்பார்; பிறகு வேறொரு பராமரிப்பாளர் கையொப்பமிடுவார்.
   நீங்கள் உங்கள் சொந்தத் திறனை மதிப்பாய்வு செய்யவோ கையொப்பமிடவோ முடியாது.
8. உங்கள் தன்னார்வ நேரங்களை CSV ஆகப் பதிவிறக்கலாம்.

**English**

1. An admin adds you as a member. Only your handle is shown, never your name.
2. Record on the official website only, and first check that its terms allow
   automation.
3. Record with `scripts/forge_record.py`. The values you type are not recorded.
4. Clean the test pages with `scripts/sanitise_fixture.py`. No real Aadhaar, mobile
   number, name or address: use made-up values only (e.g. 9876543210).
5. On the Community screen, send the YAML, the test pages, made-up test values and the
   minutes you spent.
6. If personal data is found, fix it and submit again. Otherwise the skill runs in a
   sealed sandbox.
7. A different reviewer checks it, then a different maintainer signs it. You can never
   review or sign your own skill.
8. Download your volunteer hours as a CSV.

## API

See `docs/api.md` → *Forge community*.
