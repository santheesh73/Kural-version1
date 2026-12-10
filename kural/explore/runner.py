"""The explore loop: open the site's start page, follow topic links, read typed facts.

Pure apart from the injected ``Reader`` (whose only actions are open and read), so the
same loop runs against Playwright in the worker and against fakes in tests.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from kural.documents.fields import Facts
from kural.executor.evidence import mask_snapshot, url_path
from kural.explore.browse import Reader
from kural.explore.navigator import pick, same_site
from kural.explore.reader import facts_from_text
from kural.explore.registry import Site

Outcome = str  # found | not_found | off_site | budget | cancelled | failed
# Outcomes worth an accessibility report: Kural looked and couldn't find its way.
STRUGGLES = ("not_found", "budget", "failed")


@dataclass(frozen=True)
class Budget:
    max_pages: int = 6
    time_s: float = 45.0
    max_chars: int = 64 * 1024


@dataclass
class Step:
    path: str
    via: str  # the link text followed ("" for the start page): public page text


@dataclass
class ExploreResult:
    outcome: Outcome = "not_found"
    steps: list[Step] = field(default_factory=list)
    facts: Facts | None = None
    # Where it struggled (for the accessibility report): path + masked tree.
    struggle_path: str | None = None
    struggle_snapshot: str = ""


async def explore(
    reader: Reader,
    site: Site,
    topic: set[str],
    budget: Budget,
    cancelled: Callable[[], Awaitable[bool]],
    clock: Callable[[], float] = time.monotonic,
) -> ExploreResult:
    res = ExploreResult()
    start = clock()
    visited: set[str] = set()
    read_ok = ""  # the last page that opened and was read
    url, via = site.start_url, ""
    try:
        for _ in range(budget.max_pages):
            if await cancelled():
                res.outcome = "cancelled"
                return res
            if clock() - start > budget.time_s:
                res.outcome = "budget"
                break
            remaining = max(budget.time_s - (clock() - start), 0.1)
            read_ok = ""  # until this page has opened
            await asyncio.wait_for(reader.open(url), timeout=remaining)
            here = reader.url()
            if not same_site(here, site.origin):
                # A redirect to another site: stop at once, read nothing from it.
                res.outcome = "off_site"
                return res
            visited.add(here)
            read_ok = here
            res.steps.append(Step(url_path(here), via))
            facts = facts_from_text(await reader.text(budget.max_chars))
            # The start page is a menu; facts count once Kural followed a topic link.
            if facts.fields and via:
                res.facts, res.outcome = facts, "found"
                return res
            links = await reader.links()
            i = pick(links, topic, site.origin, visited)
            if i is None:
                res.outcome = "not_found"
                break
            url, via = links[i].url, links[i].name
        else:
            res.outcome = "budget"
    except TimeoutError:
        res.outcome = "budget"
    except Exception:  # a broken page is a struggle, not a crash
        res.outcome = "failed"
    try:
        # Evidence only from a page of the site that actually loaded (not the browser's
        # error page after a refused redirect): that is what a site owner can fix.
        if read_ok and reader.url() == read_ok:
            res.struggle_path = url_path(reader.url())
            res.struggle_snapshot = mask_snapshot(await reader.snapshot(), [])
    except Exception:  # evidence is best effort
        res.struggle_snapshot = ""
    return res
