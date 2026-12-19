"""The schema owner's login, for the migration step and nothing else (audit K-07).

The API runs as ``kural_api`` (kural/db/roles.py) and so cannot change the schema or switch the
audit log's triggers off. Migrations and the role set-up still need the owner, whose password is
kept only in ``.env.postgres`` (the Postgres container's own file): the API container is never
given that file, and refuses to start if the password appears in its environment.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from kural.core.urls import password_of

OWNER_ENV_FILE = ".env.postgres"
API_ROLE = "kural_api"


def _from_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip().strip('"')
    return out


def owner_database_url(
    base_url: str, environ: Mapping[str, str], env_file: Path | None = None
) -> str:
    """The URL to migrate with.

    ``OWNER_DATABASE_URL`` wins (CI, one-off). Otherwise the owner password is
    ``POSTGRES_PASSWORD`` from the environment or ``.env.postgres``, with the host, port and
    database of ``base_url``. A ``base_url`` that is not the API's own role is already the owner
    (an older setup) and is used as it is.
    """
    explicit = environ.get("OWNER_DATABASE_URL")
    if explicit:
        return explicit
    parts = urlsplit(base_url)
    file_vars = _from_file(env_file or Path(OWNER_ENV_FILE))
    pw = environ.get("POSTGRES_PASSWORD") or file_vars.get("POSTGRES_PASSWORD", "")
    if not pw:
        if parts.username and parts.username != API_ROLE and password_of(base_url):
            return base_url
        raise RuntimeError(
            "migrations need the schema owner's password: set POSTGRES_PASSWORD or "
            f"OWNER_DATABASE_URL, or run `make keys` to create {OWNER_ENV_FILE}"
        )
    user = environ.get("POSTGRES_USER", "kural")
    host = parts.hostname or "localhost"
    netloc = f"{user}:{pw}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
