"""Apply a Forge translation export to a catalogue (docs/languages.md).

    python scripts/apply_translation_reviews.py ml export.json

The export comes from ``GET /forge/translations/{lang}/export`` (maintainers). This
script refuses it unless it is the same catalogue (language, keys) and every entry
marked reviewed carries a Forge review record for its exact text from enough different
reviewers (``kural.forge.translations.check_catalogue``). It never marks anything
reviewed by itself. Commit the result like any code change.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from kural.forge.translations import check_catalogue, raw_catalogue

ROOT = Path(__file__).resolve().parents[1]


def main(lang: str, export_path: str) -> int:
    current = raw_catalogue(lang)
    new = json.loads(Path(export_path).read_text("utf-8"))
    if new.get("lang") != lang:
        print("export is for another language", file=sys.stderr)
        return 1
    for section in ("messages", "readback"):
        if set(new[section]) != set(current[section]):
            print(f"export changes the keys of {section}", file=sys.stderr)
            return 1
    problems = check_catalogue(new)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    out = ROOT / "kural" / "core" / "translations" / f"{lang}.json"
    out.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", "utf-8")
    reviewed = sum(v.get("status") == "reviewed" for v in new["messages"].values())
    print(f"{lang}: {reviewed} messages reviewed; run the tests, then commit")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
