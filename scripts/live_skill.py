"""Render a live-skill template for a configurable target (e.g. which university).

Usage:
  python scripts/live_skill.py university_result \\
      --base-url https://results.example.ac.in --id-suffix example \\
      --name-en "Example University" --name-ta "எடுத்துக்காட்டுப் பல்கலைக்கழகம்" \\
      --tos-url https://results.example.ac.in/terms --reviewed-on 2026-12-06 \\
      --tos-notes "What the terms and robots.txt say" > draft.yaml

The output is a schema-valid DRAFT. It still carries `TODO:` lines, which the publishing
service refuses to approve, so it can only go live after a human has verified the domain
from the organisation's own pages, re-recorded the locators with Skill Forge, removed the
TODOs, and a second admin has reviewed it (docs/live-skills.md). Nothing here signs.

Every value is inserted as an escaped YAML scalar, so a name or note can't inject keys.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kural.contracts.skill import Skill
from kural.skills.loader import parse_skill

TEMPLATES = Path(__file__).resolve().parents[1] / "skills" / "live" / "templates"
_TOKEN = re.compile(r"\{\{([A-Z_]+)(?::([^}]*))?\}\}")
_SAFE_TEXT = re.compile(r"^[^\x00-\x1f\x7f{}]{1,400}$")
_ID_SUFFIX = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    base_url: str
    id_suffix: str
    name_en: str
    name_ta: str
    tos_url: str
    reviewed_on: date
    tos_notes: str


def _check_url(url: str, *, allow_path: bool = True) -> str:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    fixture = host.endswith(".kural.local")  # offline fixtures on the practice site only
    if u.scheme != "https" and not (fixture and u.scheme == "http"):
        raise TemplateError("URLs must be https")
    if not _HOST.match(host) or u.username or u.password or u.query or u.fragment:
        raise TemplateError(f"not a plain site URL: {url!r}")
    if not allow_path and u.path not in ("", "/"):
        raise TemplateError("base URL must not have a path")
    return url.rstrip("/")


def _text(v: str, what: str) -> str:
    if not _SAFE_TEXT.match(v):
        raise TemplateError(f"{what}: 1-400 printable characters, no braces")
    return v


def render(template: str, t: Target) -> tuple[str, Skill]:
    base = _check_url(t.base_url)
    values = {
        "ID": f"{template}_{t.id_suffix}",
        "HOST": (urlparse(base).hostname or "").lower(),
        "NAME_EN": _text(t.name_en, "name-en"),
        "NAME_TA": _text(t.name_ta, "name-ta"),
        "TOS_URL": _check_url(t.tos_url),
        "REVIEWED_ON": t.reviewed_on.isoformat(),
        "TOS_NOTES": _text(t.tos_notes, "tos-notes"),
    }
    if not _ID_SUFFIX.match(t.id_suffix):
        raise TemplateError("id-suffix: lowercase letters, digits, underscores")
    path = TEMPLATES / f"{template}.yaml.tmpl"
    if not path.is_file():
        raise TemplateError(f"no template {template!r}")

    def sub(m: re.Match[str]) -> str:
        name, arg = m.group(1), m.group(2)
        if name == "URL":
            if arg is None or not arg.startswith("/"):
                raise TemplateError("URL token needs a /path")
            v = base + arg
        elif name in values and arg is None:
            v = values[name]
        else:
            raise TemplateError(f"unknown token {m.group(0)}")
        # Every token sits inside a double-quoted YAML scalar: JSON escaping is valid there.
        return json.dumps(v, ensure_ascii=False)[1:-1]

    text = _TOKEN.sub(sub, path.read_text(encoding="utf-8"))
    if "{{" in text:
        raise TemplateError("unrendered token")
    return text, parse_skill(text)  # schema + every skill rule


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    names = sorted(p.name.split(".")[0] for p in TEMPLATES.glob("*.tmpl"))
    ap.add_argument("template", choices=names)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--id-suffix", required=True)
    ap.add_argument("--name-en", required=True)
    ap.add_argument("--name-ta", required=True)
    ap.add_argument("--tos-url", required=True)
    ap.add_argument("--reviewed-on", required=True, type=date.fromisoformat)
    ap.add_argument("--tos-notes", required=True)
    a = ap.parse_args(argv)
    try:
        text, _ = render(
            a.template,
            Target(
                a.base_url,
                a.id_suffix,
                a.name_en,
                a.name_ta,
                a.tos_url,
                a.reviewed_on,
                a.tos_notes,
            ),
        )
    except (TemplateError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
