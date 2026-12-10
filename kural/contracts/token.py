from __future__ import annotations

from typing import Literal

from pydantic import Field

from kural.contracts.common import Strict


class TokenPayload(Strict):
    v: Literal[1] = 1
    user_id: str
    run_id: str
    step_id: str
    skill_id: str
    skill_version: int
    values_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    nonce: str = Field(min_length=16)
    iat: int
    exp: int
    kind: Literal["user", "guardian"]
    # v2: "form" = the one token for a whole form submission (values_hash covers every
    # field in form order). Bound like every other claim: a step token can't stand in for
    # a form token or the other way round.
    scope: Literal["step", "form"] = "step"
