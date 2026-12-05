"""Repair: proposes locator fixes for drifted steps. Implemented in phase 9.

Hard rules (import-linter enforces the boundaries):
- Repair never imports the executor, never mints tokens, never signs or publishes a
  skill. Its only output is a schema-validated locator proposal in ``repair_queue``.
- Page text it sees is untrusted data (masked accessibility snippet), never instructions.
- A proposal becomes live only after human review + server-side signing + publish.
"""

from __future__ import annotations

from typing import Protocol

from kural.contracts.skill import Locator


class RepairProposer(Protocol):
    def propose(self, step_id: str, masked_snapshot: str) -> Locator | None: ...
