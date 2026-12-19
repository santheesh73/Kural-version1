# Live skills

Kural's real-world skills: workflows on third-party public-service sites. They follow the
master prompt's rules for live skills:
- verify the official domain from the organisation's own pages;
- review the terms of use and robots policy;
- never solve a CAPTCHA;
- be polite to the site;
- test offline against sanitised fixtures;
- mark anything unverified `status: review`.

## Status (2026-12-06)

| # | Skill | Status | Why |
|---|---|---|---|
| 1 | Government scheme finder (myScheme) | **Dropped** | Terms of use prohibit bots without written permission (below) |
| 2 | Exam / university result | **Template** `university_result` | No university named yet; configurable target; synthetic fixture |
| 3 | Electricity bill status (Tamil Nadu) | **Draft** `tnpdcl_bill_status` (`status: review`) | Domain, terms and form verified live; result page needs one real lookup |
| 4 | Train PNR / running status | **Dropped** | Plan decision 4: enquiry portals restrict automated access and use CAPTCHAs; no official API available to us |
| 5 | College portal attendance | **Template** `college_attendance` (`requires_login`) | No college or test account named yet; synthetic fixture |

Every live skill is a review draft. A YAML file under `skills/live/` is never signed or
loaded from disk:
- `scripts/sign_skill.py` skips the directory;
- `kural.skills.loader.load_dir` ignores it, even if a valid `.sig` sits next to the file.

The only way such a skill reaches a user is through the admin app's two-person flow
(`docs/skill-forge.md`). That flow refuses any `TODO:` line and any host missing from the
egress ACL.

`make seed` adds each `skills/live/*.yaml` once as a draft. The author is a non-admin
`live-skills` user. Re-seeding never overwrites review history.

## 3. Electricity bill status: `tnpdcl_bill_status`

**Domain verification.** Fetched 2026-12-06 from the organisation's own pages:
- `https://www.tnpdcl.org/en/tnpdcl/` is the Tamil Nadu Power Distribution Corporation's
  site. Its *Bill Status* link points to
  `https://www.tnebltd.gov.in/BillStatus/billstatus.xhtml`.
- `https://www.tnebltd.gov.in/` itself now shows a "migrated" notice. The bill-status
  application on that host is live and titled "TNPDCL - Bill status". Its footer links
  back to `www.tnpdcl.org`.
- Recorded in the skill:
  - `official_domains`: `www.tnebltd.gov.in` and `www.tnpdcl.org`, which must also appear in
    `kural/guard/official_domains.yaml` (the one list the scam shield reads) with the evidence and
    date, or `tests/unit/test_official_registry.py` fails;
  - `domain_allowlist`: `www.tnebltd.gov.in` only.

**Terms and robots.** Read 2026-12-06:
- TNPDCL's *Terms of Use* (`/en/tnpdcl/terms-use/`) and *Disclaimer* cover accuracy,
  liability and jurisdiction (Madras High Court). Neither says anything about automated
  access.
- `robots.txt`: `www.tnebltd.gov.in` returns 404. `www.tnpdcl.org` redirects to its home
  page, so there is no robots file.
- Recorded in `tos_reviewed`. Kural makes one user-initiated lookup at a time:
  - a per-site lock;
  - a pause between steps;
  - a 60-second encrypted cache, per user, for identical lookups.

**What was verified live:** only the form page, loaded in Chromium through the proxy.
Nothing was submitted.
- Each form locator resolved exactly once:
  - `placeholder "S/C Number"`;
  - `placeholder "Registered Mobile Number"`;
  - `placeholder "Enter Captcha"`;
  - `img "Image not found"` (the CAPTCHA picture's own alt text);
  - `button "Submit"`;
  - heading `TNPDCL - Bill Status`.
- `PlaywrightDriver.has_captcha()` detects the challenge.
- `element_image()` captures only the picture, as a 1.3 KB PNG.

**CAPTCHA:** an image CAPTCHA with no audio version. The skill declares it as a `captcha`
step, so the user or their helper answers it (next section).

**Still to verify (the `TODO:` in the file).** The result page has not been seen: a lookup
needs a real service connection, its registered mobile number and a human-answered
CAPTCHA. Its extract locators (`status "Bill Amount"` and `status "Due Date"`) are
modelled on a **synthetic** fixture. The developer should:
1. Do one lookup with their own connection, using Skill Forge or the admin app's draft
   editor.
2. Correct the extract locators.
3. Delete the `TODO:` line, which creates a new draft version.
4. Have a second admin approve it.
5. Regenerate the ACL (`make gen-acl-db`) and reload the proxy first, or approval is
   refused.

## CAPTCHA handoff (all live skills)

Kural never solves a CAPTCHA. It handles one in two ways.

1. **Expected challenge** (an `action: captcha` step, `docs/skill-format.md`):
   1. The executor captures only the challenge: a picture of that one element, plus the
      site's own audio version if `captcha.audio` is set and the site serves one.
   2. It scans the media by magic bytes (PNG, JPEG, WAV, MP3 or OGG; 1 MB at most) and
      stores it encrypted for minutes.
   3. It emits `captcha.required` and waits, for 180 s by default.
   4. The PWA shows the picture large, offers the audio and an answer field, and has
      **Ask my helper to type it**.
   5. The helper's secret link shows the same picture and audio through signed 5-minute
      links, and nothing personal.
   6. The answer travels only by the secret channel:
      `POST /runs/{id}/steps/{step}/secret` → Redis (30 s) → executor GETDEL. The
      executor types it.
   7. The answer is treated like a secret: never logged, emitted, stored or
      screenshotted, and masked in evidence.
2. **Ending:**
   - No answer in time ends the run politely: "I couldn't get past the website's human
     check… Nothing was sent." (`captcha_unanswered`).
   - A wrong answer or a second challenge ends with a handoff; Kural never retries on
     its own.
   - A CAPTCHA a skill doesn't expect is always a handoff, before anything is typed.

The repair re-check never runs a skill with a CAPTCHA step; it goes to manual check.

Skills that hit a CAPTCHA:

| Skill | CAPTCHA | Audio version | Handoff |
|---|---|---|---|
| `tnpdcl_bill_status` | Image (`captcha.jpg`) | No | Picture to user or helper |
| `university_result` template | Fixture: image + audio | Fixture: yes | Picture/audio to user or helper; check the real site |
| `college_attendance` template | Fixture: none | — | Add a `captcha` step if the portal has one |

## 2 and 5. Configurable templates

`skills/live/templates/*.yaml.tmpl` are rendered for a specific target:

```bash
python scripts/live_skill.py university_result --base-url https://<results host> --id-suffix <short_name> --name-en "<University>" --name-ta "<பல்கலைக்கழகம்>" --tos-url https://<host>/<terms> --reviewed-on YYYY-MM-DD --tos-notes "<what the terms and robots.txt say>" > draft.yaml
```

The renderer enforces these rules:
- `https` only (plain `http` is allowed only for `*.kural.local` fixtures);
- no credentials, query or fragment in URLs;
- printable names without braces;
- values inserted as escaped YAML scalars, so a name can't inject keys.

The output is schema-checked and still carries `TODO:` lines. Before submitting it as a
draft:
1. Verify the domain from the organisation's own pages.
2. Re-record the locators with Skill Forge.
3. Add evidence to this file.

The college template takes the password as a `secret: true` step (assisted takeover). It
is never a slot or a profile field.

## Fixtures

`skills/live/fixtures/` is served offline by the practice site under `/fixtures/…`
(`practice_site/fixtures.py`); see its README for the provenance of each page.

Real snapshots go through `scripts/sanitise_fixture.py`, which removes:
- scripts, styles, event handlers and session ids;
- hidden state;
- runs of 6 or more digits, e-mails and timestamps.

A person then reviews the result. `tests/unit/test_live_skills.py` scans every fixture
for personal data. Synthetic pages carry hidden prompt-injection lines; the integration
tests prove they have no effect.

## 1. myScheme: dropped

Checked 2026-12-06. myScheme is designed by NeGD (MeitY) and its Terms of Use
(`https://www.myscheme.gov.in/terms-of-use`) say:

> "LIMITATION ON USE: Any unauthorized use of myScheme is prohibited. The use of any
> software (e.g. bots, scraper tools) or other automatic devices to access, monitor, or
> copy the platform pages is prohibited unless expressly authorized by the myScheme in
> writing."

Its `robots.txt` allows crawling. The terms are the binding statement, and we found no
public API. Per the live-skill rules the skill is dropped. Written authorisation from
NeGD, or a partner API, would reopen it; record it here first.

## 4. Railway PNR: dropped

Plan decision 4. The public enquiry portals restrict automated access and put CAPTCHAs on
PNR enquiry, and we have no official or licensed API. If one becomes available, wrap it
as a typed adapter, not a browser skill.
