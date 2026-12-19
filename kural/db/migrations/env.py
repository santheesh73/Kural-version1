from __future__ import annotations

import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from kural.core.config import get_settings
from kural.db.models import Base
from kural.db.owner import owner_database_url

target_metadata = Base.metadata


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    # The schema owner, not the API's own login (audit K-07).
    eng = create_async_engine(owner_database_url(get_settings().database_url, os.environ))
    async with eng.connect() as conn:
        await conn.run_sync(_run)
    await eng.dispose()


asyncio.run(main())
