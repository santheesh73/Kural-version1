"""Re-record the planner suite against the configured LLM provider (manual, opt-in;
needs a key: never run in CI).

  PLANNER_PROVIDER=openai LLM_BASE_URL=https://api.groq.com/openai/v1 \\
    LLM_MODEL=llama-3.3-70b-versatile LLM_API_KEY=... uv run python scripts/record_planner.py

For each case in tests/fixtures/planner/cases.yaml it sends exactly what LLMPlanner
sends (system prompt, catalogue, *masked* utterance, forced tool) and writes the raw
tool arguments to tests/fixtures/planner/recorded/<provider>-<model>.yaml. The unit
suite replays that file against the same expectations, so a model that drifts shows
up as failing cases. Prints a pass/fail summary (no utterances, no PII: the cases are
synthetic and already masked before they leave this machine).
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from scripts._env import load_env_files  # noqa: E402

load_env_files()

from kural.contracts.skill import Skill  # noqa: E402
from kural.core.config import get_settings  # noqa: E402
from kural.llm.factory import build_llm  # noqa: E402
from kural.planner.llm import LLMError  # noqa: E402
from kural.planner.pii import mask  # noqa: E402
from kural.planner.prompt import SYSTEM_PROMPT, propose_tool, user_message  # noqa: E402
from kural.skills.catalog import to_catalog  # noqa: E402

FIX = ROOT / "tests/fixtures/planner"


async def main() -> int:
    st = get_settings()
    llm = build_llm(st)
    if llm is None:
        print("PLANNER_PROVIDER is 'fake': nothing to record", file=sys.stderr)
        return 2
    catalog = to_catalog(
        Skill.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted((ROOT / "skills/practice").glob("*.yaml"))
    )
    cases = yaml.safe_load((FIX / "cases.yaml").read_text())["cases"]
    source = f"{st.planner_provider}/{st.llm_model}"
    out: dict[str, Any] = {"source": source, "responses": {}}
    failed = 0
    for case in cases:
        if case["expect"].get("error"):
            continue  # misbehaviour cases are hand-written by design
        m = mask(case["utterance"])
        try:
            raw = await llm.call_tool(
                SYSTEM_PROMPT, user_message(catalog, m.text), propose_tool(catalog)
            )
        except LLMError as e:
            print(f"{case['id']}: provider error {e}")
            failed += 1
            continue
        out["responses"][case["id"]] = raw
    name = re.sub(r"[^a-z0-9._-]+", "-", source.lower()).strip("-")
    path = FIX / "recorded" / f"{name}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump(out, allow_unicode=True, sort_keys=False))
    print(f"wrote {path.relative_to(ROOT)}: {len(out['responses'])} responses, {failed} errors")
    print("run `make test` to score them against the expectations")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
