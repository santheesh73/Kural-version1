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
