"""Turn a captured page into an offline test fixture with nothing personal or live in it.

Usage: python scripts/sanitise_fixture.py captured.html URL > skills/live/fixtures/x/page.html

Removes: scripts, iframes, styles/stylesheets, meta tags (except charset), inline event
handlers, session ids in URLs, hidden form state (JSF ViewState etc.), runs of 6+ digits
(phone, service, account numbers), e-mail addresses and clock timestamps. Absolute form
actions become relative, so the fixture works under any path on the practice site.

Only forms, labels, headings, buttons and text survive: exactly what a skill's semantic
locators need. Fixtures are reviewed by a human before commit (docs/live-skills.md);
this is the first, mechanical pass, not a licence to skip that review.
"""

from __future__ import annotations

import re
import sys
from datetime import UTC, datetime

_DROP_BLOCKS = re.compile(
    r"<(script|noscript|iframe|style|object|embed|template)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL
)
_DROP_TAGS = re.compile(r"<(link|meta|base)\b(?![^>]*\bcharset=)[^>]*>", re.IGNORECASE)
_HANDLERS = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_URLS = re.compile(r"""(href|src|action)\s*=\s*(["'])\s*javascript:[^"']*\2""", re.IGNORECASE)
_SESSION = re.compile(r";(?:jsessionid|sessionid|sid)=[^\"'?&#<>\s]*", re.IGNORECASE)
_SESSION_Q = re.compile(r"([?&])(?:jsessionid|sessionid|sid|token)=[^\"'&#<>\s]*&?", re.IGNORECASE)
_HIDDEN = re.compile(r"(<input\b[^>]*\btype=[\"']hidden[\"'][^>]*\bvalue=)([\"'])[^\"']*\2", re.I)
_HIDDEN_REV = re.compile(
    r"(<input\b[^>]*\bvalue=)([\"'])[^\"']*\2([^>]*\btype=[\"']hidden[\"'])", re.I
)
_ACTION = re.compile(r"""(\baction=)(["'])(?:https?://[^/"']+)?/(?:[^"'?#]*/)?([^/"'?#]*)""", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DIGITS = re.compile(r"\d{6,}")
_CLOCK = re.compile(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\s+\d{1,2}:\d{2}(?::\d{2})?\b")
_BLANK = re.compile(r"\n\s*\n+")


def sanitise(html: str, source_url: str, captured: datetime | None = None) -> str:
    out = _DROP_BLOCKS.sub("", html)
    out = _DROP_TAGS.sub("", out)
    out = _HANDLERS.sub("", out)
    out = _JS_URLS.sub(r"\1=\2#\2", out)
    out = _SESSION.sub("", out)
    out = _SESSION_Q.sub(r"\1", out)
    out = _HIDDEN.sub(r"\1\2fixture\2", out)
    out = _HIDDEN_REV.sub(r"\1\2fixture\2\3", out)
    out = _ACTION.sub(r"\1\2\3", out)
    out = _EMAIL.sub("user@example.invalid", out)
    out = _CLOCK.sub("01-01-2026 00:00:00", out)
    out = _DIGITS.sub(lambda m: "0" * len(m.group()), out)
    out = _BLANK.sub("\n", out)
    when = (captured or datetime.now(UTC)).strftime("%Y-%m-%d")
    note = (
        f"<!-- Kural fixture: sanitised snapshot of {source_url} captured {when}. Scripts, "
        "session ids, hidden state, numbers, e-mails and timestamps removed. -->\n"
    )
    return note + out.strip() + "\n"


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        sys.stdout.write(sanitise(f.read(), sys.argv[2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
