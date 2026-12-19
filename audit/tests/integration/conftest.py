"""Audit integration harness: reuses the repo's real-stack fixtures (Postgres + Redis +
worker + practice site). Run with:  pytest -o addopts="" audit/tests/integration
NEVER run alongside another DB-using suite: the repo conftest resets the schema."""
from tests.integration.conftest import *  # noqa: F401,F403
