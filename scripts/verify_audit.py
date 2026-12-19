"""Check the audit log's chain against the heads published outside the database (audit K-07).

    python scripts/verify_audit.py [--anchors PATH]

Exit 0 and the event count when the chain is intact and holds every published head; exit 1 and
the first problem otherwise. Read-only: it connects as the API's role and writes nothing.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path


async def _run(anchor_path: str) -> int:
    from kural.audit.anchor import read_anchors
    from kural.audit.store import DbAudit
    from kural.core.config import get_settings
    from kural.core.errors import AuditChainError
    from kural.db.session import sessionmaker

    s = get_settings()
    try:
        anchors = read_anchors(Path(anchor_path)) if anchor_path else []
        n = await DbAudit(sessionmaker(), s.audit_pepper.encode()).verify(anchors)
    except (AuditChainError, ValueError) as e:
        print(f"AUDIT LOG PROBLEM: {e}", file=sys.stderr)
        return 1
    print(f"audit log intact: {n} events, {len(anchors)} published head(s) all present")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--anchors", default="", help="published heads (default: AUDIT_ANCHOR_PATH)")
    a = ap.parse_args()
    path = a.anchors
    if not path:
        from kural.core.config import get_settings

        path = get_settings().audit_anchor_path
    return asyncio.run(_run(path))


if __name__ == "__main__":
    raise SystemExit(main())
