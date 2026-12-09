"""The ORM models and the Alembic migrations describe the same schema.

A model change without a migration (or the reverse) would pass unit tests against
``create_all`` and then fail, or silently differ, on a real database.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.conftest import ENV

pytestmark = pytest.mark.integration


def test_models_match_migrations(stack: dict[str, Any]) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    from kural.db.models import Base

    url = ENV["DATABASE_URL"].replace("+asyncpg", "+psycopg")
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    finally:
        engine.dispose()
    assert diff == [], diff
