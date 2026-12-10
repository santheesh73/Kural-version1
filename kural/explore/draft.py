"""Turn a successful explore run into a skill *draft* for the Forge (docs/explore-mode.md).

The draft is text for a contributor to finish and submit through the Forge review, never
something that runs: it carries TODO markers, no fixtures and no ToS review, so it can't
pass the Forge's checks until a person has done that work. Only public page text goes
in (paths and the link names that were followed), every value quoted by the YAML
dumper, so page text can't add keys.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from kural.explore.registry import Site

_SLUG = re.compile(r"[^a-z0-9]+")


def _skill_id(host: str, run_id: str) -> str:
    base = _SLUG.sub("_", host.lower()).strip("_")[:40] or "site"
    return f"explore_{base}_{run_id.replace('-', '')[:8]}"


def draft_yaml(site: Site, explore_id: str, steps: list[dict[str, str]], facts: list[str]) -> str:
    """``steps``: [{path, via}] as stored; ``facts``: the typed fact names that were read
    (amount, due_date, …). Values are never included."""
    out_steps: list[dict[str, Any]] = [
        {
            "id": "open_start",
            "action": "goto",
            "url": site.origin + (steps[0]["path"] if steps else site.start),
            "risk": "read",
        }
    ]
    for i, st in enumerate(steps[1:], start=1):
        out_steps.append(
            {
                "id": f"follow_{i}",
                "action": "click",
                "locator": {"role": "link", "name": st.get("via", "")[:120]},
                "risk": "read",
            }
        )
    extract: dict[str, Any] = {}
    for name in sorted(set(facts)):
        kind = "date" if "date" in name else "currency" if "amount" in name else "text"
        extract[name] = {"locator": {"text": "TODO"}, "type": kind}
        out_steps.append({"id": f"read_{name}", "action": "extract", "extract_as": name})
    doc: dict[str, Any] = {
        "schema_version": 2,
        "id": _skill_id(site.host, explore_id),
        "version": 1,
        "explore_origin": explore_id,
        "title": {"ta": "TODO", "en": f"TODO: notice on {site.name.en}"},
        "description": {"ta": "TODO", "en": "TODO"},
        "example_utterances": {"ta": ["TODO"], "en": ["TODO"]},
        "official_domains": [site.host],
        "domain_allowlist": [site.host],
        "requires_login": False,
        "tos_reviewed": {"url": "TODO", "reviewed_on": "TODO", "notes": "TODO"},
        "slots": {},
        "steps": out_steps,
        "extract": extract,
        "speak": {"ta": "TODO", "en": "TODO"},
        "on_failure": {"ta": "TODO", "en": "TODO"},
    }
    head = (
        "# Draft from an explore run. Before submitting to the Forge: review the site's\n"
        "# terms, replace every TODO (extract locators too), add fixtures, and keep every\n"
        "# step read-only.\n"
    )
    return head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100)
