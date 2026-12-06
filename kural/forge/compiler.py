"""Skill Forge compiler: a captured recording → a *draft* skill (YAML text).

The draft is deliberately incomplete where only a human can decide: Tamil text, slot
questions, the ToS review, what to speak. Those fields hold ``TODO:`` markers, and
publishing refuses any skill that still contains one. Every click is ``write`` by default
(a confirmation is asked) until a reviewer lowers it; nothing is ever ``irreversible``
by default because that needs a deliberate guardian decision.

A recording is untrusted input (it comes from a browser): it is re-validated here, and a
``value_template`` must be exactly one ``{placeholder}`` — so a recording that carries a
literal typed value is refused, never compiled.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlsplit

import yaml
from pydantic import Field

from kural.contracts.common import Strict
from kural.contracts.skill import Action
from kural.forge.interfaces import CapturedStep

TODO = "TODO:"
PLACEHOLDER = re.compile(r"^\{([a-z][a-z0-9_]{0,40})\}$")
ON_FAILURE = {
    "ta": "மன்னிக்கவும், இப்போது இதை முடிக்க முடியவில்லை. பிறகு மீண்டும் முயற்சிக்கலாம்.",
    "en": "Sorry, I couldn't finish this right now. We can try again later.",
}


class ForgeError(ValueError):
    pass


class Recording(Strict):
    start_url: str = Field(max_length=500)
    steps: list[CapturedStep] = Field(min_length=1, max_length=60)
    skipped: int = Field(default=0, ge=0, le=1000)  # steps the recorder could not capture


def validate_recording(rec: Recording) -> str:
    """Return the target host; refuse anything that isn't a clean, value-free recording."""
    u = urlsplit(rec.start_url)
    if u.scheme not in ("https", "http") or not u.hostname:
        raise ForgeError("start_url must be an http(s) URL")
    for st in rec.steps:
        if st.action == Action.GOTO:
            raise ForgeError("only the start URL may be navigated to")
        if st.locator is None:
            raise ForgeError("every captured step needs a semantic locator")
        if st.value_template is not None and not PLACEHOLDER.match(st.value_template):
            raise ForgeError("values must be {placeholders}; literal values are refused")
        if st.action in (Action.FILL, Action.SELECT) and not (st.value_template or st.secret):
            raise ForgeError("a fill/select step needs a placeholder or must be secret")
        if st.secret and (st.action != Action.FILL or st.value_template is not None):
            raise ForgeError("secret steps are fills without a value")
    return u.hostname.lower()


def _uniq(base: str, used: set[str]) -> str:
    sid, n = base[:60], 2
    while sid in used:
        sid, n = f"{base[:56]}_{n}", n + 1
    used.add(sid)
    return sid


def compile_draft(skill_id: str, version: int, title_en: str, rec: Recording) -> str:
    host = validate_recording(rec)
    todo_ta = f"{TODO} தமிழில் எழுதவும்"
    used: set[str] = set()
    slots: dict[str, object] = {}
    extract: dict[str, object] = {}
    steps: list[dict[str, object]] = [
        {"id": _uniq("open", used), "action": "goto", "url": rec.start_url, "risk": "read"}
    ]
    for i, st in enumerate(rec.steps, 1):
        assert st.locator is not None
        loc = st.locator.model_dump(exclude_none=True)
        if st.action == Action.EXTRACT:
            name = f"value_{len(extract) + 1}"
            extract[name] = {"locator": dict(loc), "type": "text"}
            steps.append(
                {
                    "id": _uniq(f"read_{name}", used),
                    "action": "extract",
                    "locator": loc,
                    "extract_as": name,
                }
            )
            continue
        step: dict[str, object] = {"action": st.action.value, "locator": loc}
        if st.secret:
            step |= {
                "id": _uniq(f"secret_{i}", used),
                "secret": True,
                "risk": "write",
                "secret_prompt": {"ta": todo_ta, "en": f"{TODO} what to ask for"},
            }
        elif st.value_template:
            m = PLACEHOLDER.match(st.value_template)
            assert m is not None
            slot = m.group(1)
            slots.setdefault(
                slot,
                {"type": "text", "ask": {"ta": todo_ta, "en": f"{TODO} ask for {slot}"}},
            )
            step |= {"id": _uniq(f"fill_{slot}", used), "value": st.value_template, "risk": "read"}
        else:
            # Clicks and checks change things until a reviewer says otherwise.
            step |= {"id": _uniq(f"{st.action.value}_{i}", used), "risk": "write"}
        # Readable order for the reviewer: id first.
        steps.append({"id": step.pop("id"), **step})
    origin = f"{urlsplit(rec.start_url).scheme}://{urlsplit(rec.start_url).netloc}"
    doc: dict[str, object] = {
        "id": skill_id,
        "version": version,
        "title": {"ta": todo_ta, "en": title_en},
        "description": {"ta": todo_ta, "en": f"{TODO} describe what this does"},
        "example_utterances": {"ta": [], "en": []},
        "official_domains": [host],
        "tos_reviewed": {
            "url": f"{origin}/terms",
            "reviewed_on": date.today().isoformat(),
            "notes": f"{TODO} record the terms-of-service review",
        },
        "requires_login": False,
        "domain_allowlist": [host],
        "slots": slots,
        "steps": steps,
        "extract": extract,
        "speak": {"ta": todo_ta, "en": f"{TODO} what Kural says at the end"},
        "on_failure": ON_FAILURE,
    }
    return "# Draft from Skill Forge: resolve every TODO before review.\n" + yaml.safe_dump(
        doc, sort_keys=False, allow_unicode=True, width=100
    )
