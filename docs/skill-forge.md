# Skill Forge, publishing and repair

Admins author and fix skills; nothing an admin (or a model) produces runs until a
**second admin** approves it and the **API signs it server-side**. The executor only
ever runs `published`, signature-verified skills.

## Lifecycle

```
recording ──compile──▶ draft YAML ──edit──▶ POST /admin/skills/drafts ──▶ status "review" (unsigned)
repair proposal ──re-check──▶ accept ──────────────────────────────────▶ status "review" (unsigned)
"review" ──approve (different admin)──▶ signed + "published"      ──reject──▶ "rejected"
any version ──retire (one admin, immediate kill switch)──▶ "retired"
```

* **Drafts** are schema-validated on the way in; the version must be exactly the next
  one. They are unsigned, so they can't run.
* **Approve** (`kural/skills/publishing.py`) refuses when the reviewer wrote the version,
  when any `TODO:` marker is left, or when a host is missing from the egress ACL. It
  then signs with `SKILL_SIGNING_KEY` (API process only; worker/beat get it blanked),
  re-loads the result with the *public* ring and ACL exactly as the executor will, and
  publishes. Every step is audited (`skill.draft_created`, `skill.published`,
  `skill.rejected`).
* **Solo-dev override**: `ALLOW_SOLO_REVIEW=true` lets the author approve, but only in
  dev/test, and every use is audited as `skill.solo_review`. In prod it is ignored.
* **ACL**: publishing never widens network reach. `GET /admin/acl` shows hosts needed by
  published + in-review skills vs. the proxy's list; `make gen-acl-db`
  (`scripts/gen_proxy_acl.py --from-db`) regenerates it; reload the proxy, then approve.

## Skill Forge (recording)

`make forge-record URL=https://site/start` opens a **headed** Chromium (through
`PROXY_URL` when set). The admin uses the site as a user would; Alt+click marks a value
to read out. Closing the window writes `recording.json`.

* The page script (`scripts/forge_capture.js`) reports **which** element changed or was
  clicked (role, accessible name, label, placeholder) and how many elements share that
  description. It **never reads an input's value**.
* Values become `{placeholders}` named after the field label at capture time; password
  fields become `secret` steps with no value.
* A target is kept only if its `{label}` / `{role,name}` / `{placeholder}` is unique on
  the page and passes the locator validator. Otherwise it is skipped with a warning,
  never turned into CSS or XPath.

Upload the JSON in the admin app (Skill Forge → Upload). The server re-validates it
(`kural/forge/compiler.py`): a `value_template` must be exactly one `{placeholder}`, so
a recording carrying a literal value is refused, as are extra navigations and steps
without a semantic locator. **Compile** produces a conservative draft:

* every click/check is `risk: write` (asks for confirmation) until a reviewer lowers it;
  nothing is `irreversible` by default (that needs a deliberate guardian decision);
* Tamil text, slot questions, the ToS review and the final spoken sentence are `TODO:`
  markers, and approval refuses any skill that still has one.

## Repair

1. **Drift** (a post-condition fails, or a locator no longer resolves): the executor
   records a `repair_queue` row with the old locator, the URL *path* only, and a
   **masked ARIA snapshot** (`kural/executor/evidence.py`). Every field value is
   replaced with `[value]`, every value typed in that run is removed, and the redactor
   masks digit runs, phones, e-mails and tokens. It is capped at 8 KB.
2. **Propose** (admin, `POST /admin/repair-queue/{id}/propose`, `kural/repair/queue.py`):
   the snapshot is parsed into `(role, name)` candidates of the same kind. The
   deterministic proposer picks the most similar name and refuses ties and weak matches.
   With an LLM configured, the model sees the old locator and the numbered candidates and
   may only answer an **index from a closed enum**. It can't write a selector, a value
   or any text. The chosen candidate is rebuilt as a `Locator`, whose validator refuses
   CSS/XPath-shaped names. The snapshot is untrusted page text and is never sent to the
   planner.
3. **Re-check** (worker task `kural.repair_probe`, `kural/executor/probe.py`): only for
   skills whose every step is `read`. It loads the signed version, swaps the one locator,
   and re-validates the skill. Then it replays the drifted run's own read in a fresh
   browser context through the proxy, with no user events, no receipt, and per-step
   audit kept in memory. Results are `verified`, `check_failed`, or `needs_manual_check`
   (write skills, deleted runs).
4. **Accept** (only `verified` or `needs_manual_check`) creates the next version as a
   draft. A different admin reviews the diff and approves (server-side signing).

The repair module can't import the executor, Playwright, the API, signing or publishing.
The executor can't import repair or publishing (import-linter).

## Admin screens

Overview (audit chain, ACL status), Skills & review (diff, author warning, approve /
reject / retire, refusal reasons), Skill Forge (upload → compile → edit → submit),
Repair queue (before/after locator, masked evidence marked untrusted, re-check result,
propose / accept / dismiss), Skill health (loads? signature + ACL; runs, failures and
open drifts in the last 7 days), Evals (`eval_runs`, filled by `make eval` in phase 11).
The admin app still signs in with the dev login only (see residual risks).
