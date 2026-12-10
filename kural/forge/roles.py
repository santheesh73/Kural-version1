"""Forge roles (docs/forge-community.md).

contributor < reviewer < maintainer < admin: each role can do what the ones below it
can. Roles say what someone *may* do; the two-person rule (``kural.forge.community``)
says what nobody may do alone, whatever their role: review or sign their own work.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

Role = Literal["contributor", "reviewer", "maintainer", "admin"]
RANK: dict[str, int] = {"contributor": 1, "reviewer": 2, "maintainer": 3, "admin": 4}


def holds(roles: Iterable[str], need: Role) -> bool:
    return max((RANK.get(r, 0) for r in roles), default=0) >= RANK[need]
