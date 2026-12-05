"""Conversation state between turns: encrypted in Redis, per user, short TTL.

The state can hold slot values the user said (e.g. a service number), so it is
encrypted with the field cipher under a context bound to the user and dialog id, and
expires after ``dialog_ttl_s``. It is deleted as soon as the run starts or ends.
"""

from __future__ import annotations

import secrets

from kural.api.state import AppState
from kural.dialog.engine import DialogState


def new_id() -> str:
    return secrets.token_hex(16)


def _key(user_id: str, dialog_id: str) -> str:
    return f"kural:dialog:{user_id}:{dialog_id}"


def _ctx(user_id: str, dialog_id: str) -> str:
    # Binds the ciphertext to its owner and id: a blob can't be replayed elsewhere.
    return f"dialog:{user_id}:{dialog_id}"


async def load(st: AppState, user_id: str, dialog_id: str) -> DialogState | None:
    raw = await st.redis.get(_key(user_id, dialog_id))
    if raw is None:
        return None
    blob = raw.decode() if isinstance(raw, bytes) else str(raw)
    return DialogState.model_validate_json(st.cipher.decrypt(_ctx(user_id, dialog_id), blob))


async def save(st: AppState, user_id: str, dialog_id: str, state: DialogState) -> None:
    blob = st.cipher.encrypt(_ctx(user_id, dialog_id), state.model_dump_json())
    await st.redis.set(_key(user_id, dialog_id), blob, ex=st.settings.dialog_ttl_s)


async def drop(st: AppState, user_id: str, dialog_id: str) -> None:
    await st.redis.delete(_key(user_id, dialog_id))
