from __future__ import annotations

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from kural.core.config import get_settings


@lru_cache(maxsize=1)
def engine() -> AsyncEngine:
    # NullPool: the executor runs each task in a fresh event loop; pooled asyncpg
    # connections can't cross loops.
    return create_async_engine(get_settings().database_url, poolclass=NullPool)


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine(), expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as s:
        yield s
