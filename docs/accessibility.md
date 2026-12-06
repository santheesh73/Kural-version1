# Accessibility (PWA)

Kural is built for people who are blind, have low vision, or are elderly and less used to
phones. The target is **WCAG 2.2 AA**, Tamil first. This page lists what the PWA does and
how each item is tested.

## Principles
- **Voice and text are equal.** Everything Kural says is also shown as text in one polite
  live region (`role="status"`, `aria-live="polite"`). The text box ("Type instead /
  தட்டச்சு செய்யவும்") is always under the talk button. It is a permanent
  accessibility option, not a developer tool.
- **One big control.** Home has one large hold-to-talk button: press and hold on touch,
  or hold Space/Enter on a keyboard. Start and stop are marked by earcons (distinct pitch
  *and* rhythm) and vibration; both can be turned off in Settings.
- **Never colour alone.** States are given in words ("Listening…", "Waiting for your
  helper"), `aria-pressed`, and shape (pressed scale), never by colour only.
- **Tamil first.** Every string is `{ta, en}` (a unit test fails on a missing value).
  `<html lang>` follows the chosen language; Noto Sans Tamil is bundled (no font CDN).
  The language button shows the *other* language's name in that language, with `lang` set.

## Screens
| Screen | Notes |
|---|---|
| Welcome | Language first; passkey sign-up/sign-in (no passwords); phone-code fallback that never says whether a number exists; developer sign-in in dev builds only |
| Consent | Notice shown and read aloud on request; agree by button, typed or spoken "yes" (≥ 0.8 confidence); "Not now" signs out |
| Home + Clarify | One question at a time; yes/no questions also get large Yes / No buttons |
| Working / Result | Polite live region; Repeat, Slower, Spell out numbers; Stop at any time; "New request" when finished; download link for files |
| Confirm | `alertdialog`, focus trapped, focus starts on **No**, Escape = No, read-back spoken; visible countdown with Repeat; answer by button, typing or holding to talk |
| Secret entry | Numeric keypad, `type=password`, one-time-code autocomplete; value never in React state, cleared on submit |
| Website puzzle (CAPTCHA) | Kural says it won't solve it; the site's picture shown large (alt text) and its audio version with controls when the site has one (no captions: a transcript would be the answer); visible text answer field; "Ask my helper to type it" is the route for users who can't see or hear it |
| Helper pending | "Waiting for your helper" text + speech after the user's yes |
| Receipts | "What did you do?" replay, spoken and shown |
| My details | Last 4 only, spaced for screen readers ("9 0 1 2"); typed value cleared after save |
| Helper settings | Pairing code shown large and spoken digit by digit |
| Settings | Language, speech rate, digit-by-digit, dialect hint, sounds/vibration, server voice, receipt retention |
| Data & privacy | Consent state + withdraw, backup phone, devices, sign out, delete my data (confirm dialog, focus starts on Cancel) |
| Offline | Shown in place of everything while offline, in the chosen language; switches back by itself |

## Interaction rules
- **Targets ≥ 48 px**: root font is 20 px, so `.btn` and inputs (`min-h-12`, 3 rem) are 60 px;
  checkbox and radio rows are 60 px high and the whole label is the target.
- **Current page** in the menu: `aria-current="page"`, underline and inverted colours.
- **Focus:** visible focus ring everywhere; skip link to main content; dialogs follow
  the WAI-ARIA pattern (trap, Escape, restore focus on close).
- **Time limits:** the only limit is the server's confirmation window. It is shown as a
  countdown, Repeat re-reads the question, and running out is always the safe outcome
  ("no"). The countdown is not a live region, so it does not interrupt every second.
- **Reduced motion:** `prefers-reduced-motion` disables transitions; the only motion
  (talk-button press) is `motion-safe` only.
- **Speech:** the browser's voice by default; optional server voice (better Tamil,
  numbers rewritten for listening). Server failures fall back to the browser voice.
  Voice commands: repeat, slower, spell out, stop.
- **Microphone problems** (no permission, no device, voice service down) are announced
  and focus moves to the text box.

## Offline and caching
The Workbox service worker precaches the **app shell only** (HTML, JS, CSS, fonts,
manifest). There is no runtime caching and `/api` is excluded from the navigation
fallback, so receipts, profile data and run events are never cached on the device.

## Tests
- **vitest-axe** on every screen in Tamil and English (Home, Receipts, Practice,
  Settings, Run, My details, Helper, Data & privacy), plus Welcome, Consent, Offline,
  the re-auth dialog, Confirm and Secret entry (`apps/pwa/src/app.test.tsx`).
  jsdom has no canvas, so colour contrast is checked in the browser E2E.
- **Playwright + axe-core** (including colour contrast) on every screen, in English
  and Tamil, and the Tamil offline screen.
- **Keyboard-only E2E** for a read (bill) and a write (request with secret + confirm):
  only Tab, typing and Enter; asserts focus stays in the confirm dialog.
- E2E also covers practice read, write, secret, Stop, the guardian (irreversible)
  flow, and a real passkey sign-up/sign-in through Chromium's virtual authenticator.

## Manual checks before a release
Automated checks do not replace people. Before each release, test with TalkBack
(Android, Tamil voice) and NVDA (Windows): sign up, consent, a bill read, a request with
a PIN, and stopping a run. Also check at 200 % zoom and in high-contrast mode. Record the
results in the release notes.

## Phase 11 audit
A review of every screen against WCAG 2.2 AA, plus the new admin Evals screen:
- **Automated:** vitest-axe (PWA and admin, Tamil and English) and Playwright + axe-core
  with colour contrast run on every screen in CI. No violations.
- **Keyboard:** read and write flows run with Tab, typing and Enter only (E2E). Dialogs
  trap focus and restore it; Confirm starts on **No**; Delete starts on **Cancel**.
- **What is spoken:**
  - Extracted text is now limited to short, pattern-matched values (`docs/skill-format.md`),
    so a page can't make Kural read out a long sentence, a link or a phone number.
  - Personal numbers are always spoken as their last 4 digits. "Spell out" reads digits
    one by one.
  - Failure lines (`on_failure`) say what to do next, not what went wrong inside.
- **Silence:** the latency eval checks that the first thing the user hears arrives within
  3 s (p95). Slow steps say "still working" every 3 s.
- **Admin Evals screen:** pass/fail is a word (not colour alone). Each pass bar is
  written next to its number. Results are a captioned table and description lists.
- **Not yet done (needs people):** the TalkBack/NVDA checks above, and the user study
  (`evals/user_study/`), which compares Kural with the tester's own screen reader and
  measures SUS in Tamil.
