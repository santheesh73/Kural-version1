"""UUIDv7 ids: time-ordered, so DB indexes stay append-friendly."""

from __future__ import annotations

import uuid

import uuid6


def new_id() -> uuid.UUID:
    return uuid.UUID(str(uuid6.uuid7()))
