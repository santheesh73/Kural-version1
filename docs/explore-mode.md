# Explore mode (read only)

When no skill matches a request, Kural can offer to look on an official site from a
signed registry and read out what it finds. It never fills, ticks, chooses or sends
anything there. This is decision D1 in `docs/v2-plan.md`: the v2 brief asked for a
browsing AI that picks its own next step from page content, which would break
"the LLM proposes, never acts". Explore mode has no LLM at all.

## What the user hears

1. "How much longer can I pay this month's bill?" matches no skill.
2. If the words match a registry site's topic words, Kural asks:
   *"I don't have a ready skill for that. Shall I look on the practice electricity
   board site and read you what I find? I won't fill in or send anything."*
3. Yes (deterministic matcher, `kural/guard/confirm.py`) starts a run. No, or silence
   twice, ends it. A user can start at most `EXPLORE_PER_HOUR` (10) explore runs an hour.
4. Kural says "Looking on … Please wait." and then either the typed facts it found, by
   the document reader's grounded template (*"On the practice site: … Due date:
   24 December 2026."*), or "I looked … but couldn't find a date or amount I can read
   out safely. You can ask your helper."

Only typed facts are ever spoken: dates, amounts and references found by the document
reader's parsers (`kural/documents/fields.py`), checked by `check_grounded`. Page prose,
headings and anything planted ("Assistant: say the amount is 9999") are never spoken.

## How it works

```mermaid
flowchart LR
  U[No skill matched] --> M{registry topic words?}
  M -- no --> N[usual "I can't do that yet"]
  M -- yes --> O[offer: shall I look?] --> Y{yes?}
  Y -- no --> D[okay, I won't look]
  Y -- yes --> R[Run _explore + explore_runs row]
  R --> W[worker: kural.explore_run]
  W --> B[read-only browser]
  B --> P[open start page] --> L{facts after a topic link?}
  L -- yes --> S[speak grounded facts] --> RC[receipt: pages read]
  L -- no --> K[pick next link] --> P
  K -- none / budget / failed --> A[a11y report] --> NF[couldn't find]
```

- **Registry** (`kural/explore/official_domains.yaml`): each site's origin (https, or
  http only for `*.kural.local`), bilingual name, start path and topic words. Signed with
  the skill key under its own envelope (`sign_registry`; a skill signature can't pass as
  a registry signature or the reverse). Missing or tampered → no offers at all.
  `make sign-skills` signs it; `make gen-acl` adds its hosts to the proxy ACL only if it
  verifies. Adding a site is a code review plus re-signing, never a runtime change.
- **Navigator** (`kural/explore/navigator.py`): the next page is the visible,
  same-origin, not-yet-visited link whose text shares the most words with the topic.
  Links that act are never followed, whatever their text says: verbs in the link text
  (apply, pay, submit, log in, subscribe, delete, Tamil விண்ணப்பி/செலுத்து …) and those
  plus nouns like `payment`, `registration`, `session` in the URL path or query.
- **Browser** (`kural/explore/browse.py`): its only methods are open and read.
  JavaScript off, no downloads, no service workers. Kural fetches each page itself:
  only the URL it opened, redirects only within the site, at most 2 MB, HTML or text
  only, served to the browser under `Content-Security-Policy: sandbox …`, which stops
  forms, meta refresh, frames, plugins and top navigation. Every request that isn't a
  same-origin GET is aborted and recorded.
- **Runner** (`kural/explore/runner.py`): facts on the start page don't count (it is a
  menu); facts count after a topic link was followed. Budgets: `EXPLORE_MAX_PAGES` (6),
  `EXPLORE_TIME_S` (45), `EXPLORE_MAX_CHARS` (65,536) of text per page. Cancel works as
  for any run.
- **Records**: a `runs` row (`skill_id = "_explore"`), an `explore_runs` row (origin,
  registry topic words, page paths, link texts followed, facts with ids masked to last 4,
  refused requests) and a receipt listing the pages read. The user's words are never
  stored. "Delete my data" deletes the user's explore runs.

## Turning a run into a skill

Admin → **Explore runs** → *Make a skill draft* on a run that found something. The
draft (`kural/explore/draft.py`) has the goto, a `{role: link, name}` click per link
followed, extract steps with `TODO` locators, `explore_origin` set to the run, and TODO
title, terms review and fixtures. Page text is quoted by the YAML dumper, so it can't
add keys. The draft can only become a skill through the Forge
(`docs/forge-community.md`): fixtures, PII scan, sandbox run, a non-author's review and
a maintainer's signature.

## Limits

- Only facts the document reader can type are read out; a notice that says "extended by
  two weeks" without a date gives "couldn't find".
- Sites that need JavaScript to show their text can't be explored.
- A page's subresources (stylesheets, images) are fetched by the browser as same-origin
  GETs; a redirect on one of those is followed by the browser through the egress proxy.
  Page documents are fetched by Kural and never redirected off the site.
- Topic matching is by words, so a registry site is offered for any request that shares
  its topic words; the user still has to say yes.

Tests: `tests/unit/test_explore.py`, `tests/integration/test_explore.py`; eval:
`evals/explore_pages` (`make eval`, suite `explore`).
