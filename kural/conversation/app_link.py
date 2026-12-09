"""A link that sends a WhatsApp user to the PWA to finish a step there (docs/channels.md):
typing a secret, or confirming a write (a linked number alone can't confirm: D3).

The link is NOT a bearer link: opening it does nothing on its own. The PWA page needs
the user's own signed-in session, and the API checks that the session's user owns the
run. The link only says which run to open, so it is:

* opaque: a random id; the run and step live in Redis, never in the URL;
* short-lived: 5 minutes;
* single-use: resolving it deletes it.

In the PWA, everything is v1: the run screen shows the Guard's read-back and takes the
yes, or takes the secret through ``POST /runs/{id}/steps/{step}/secret`` → Redis
(30 s) → executor GETDEL → typed.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass

from kural.api.state import AppState

TTL_S = 300


@dataclass(frozen=True)
class Target:
    run_id: str
    step_id: str


def _key(token: str) -> str:
    # Stored hashed: a Redis dump doesn't hold usable link ids.
    return "applink:" + hashlib.sha256(token.encode()).hexdigest()


async def issue(st: AppState, user_id: uuid.UUID, run_id: str, step_id: str) -> str:
    token = secrets.token_urlsafe(18)
    body = json.dumps({"u": str(user_id), "r": run_id, "s": step_id})
    await st.redis.set(_key(token), body, ex=TTL_S)
    return f"{st.settings.public_app_url.rstrip('/')}/continue#l={token}"


async def resolve(st: AppState, user_id: uuid.UUID, token: str) -> Target | None:
    if not 16 <= len(token) <= 64:
        return None
    raw = await st.redis.getdel(_key(token))
    if not raw:
        return None
    data = json.loads(raw)
    if data.get("u") != str(user_id):
        # Someone else's link (a forwarded message): it is spent, and opens nothing.
        return None
    return Target(run_id=str(data["r"]), step_id=str(data["s"]))
