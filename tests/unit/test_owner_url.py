"""K-07: only the migration step uses the schema owner's login."""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest

from kural.db.owner import owner_database_url

API_URL = "postgresql+asyncpg://kural_api:{pw}@postgres:5432/kural"


def test_the_owner_password_comes_from_the_environment(tmp_path: Path) -> None:
    api_pw, owner_pw = secrets.token_hex(12), secrets.token_hex(12)
    url = owner_database_url(
        API_URL.format(pw=api_pw), {"POSTGRES_PASSWORD": owner_pw}, tmp_path / "none"
    )
    assert url == f"postgresql+asyncpg://kural:{owner_pw}@postgres:5432/kural"
    assert api_pw not in url


def test_or_from_the_postgres_env_file(tmp_path: Path) -> None:
    owner_pw = secrets.token_hex(12)
    f = tmp_path / ".env.postgres"
    f.write_text(f"POSTGRES_PASSWORD={owner_pw}\n")
    url = owner_database_url(API_URL.format(pw="x" * 12), {}, f)
    assert url.startswith(f"postgresql+asyncpg://kural:{owner_pw}@")


def test_an_explicit_owner_url_wins(tmp_path: Path) -> None:
    pw = secrets.token_hex(12)
    explicit = f"postgresql+asyncpg://kural:{pw}@db:5432/other"
    got = owner_database_url(
        API_URL.format(pw="x" * 12), {"OWNER_DATABASE_URL": explicit}, tmp_path / "none"
    )
    assert got == explicit


def test_an_old_setup_whose_url_is_already_the_owner_is_left_alone(tmp_path: Path) -> None:
    pw = secrets.token_hex(12)
    old = f"postgresql+asyncpg://kural:{pw}@localhost:5432/kural"
    assert owner_database_url(old, {}, tmp_path / "none") == old


def test_the_api_login_is_never_used_to_migrate(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="schema owner"):
        owner_database_url(API_URL.format(pw=secrets.token_hex(12)), {}, tmp_path / "none")
