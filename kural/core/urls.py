"""Connection-URL credentials (audit K-09). Pure helpers: no settings, no I/O."""

from __future__ import annotations

from urllib.parse import quote, urlsplit, urlunsplit

# Passwords people (and old versions of this repo) reach for first. None of them is ever a
# credential here, in any environment: Postgres and Redis hold secrets, tokens and nonces.
WEAK_PASSWORDS = frozenset(
    {
        "",
        "kural",
        "redis",
        "postgres",
        "password",
        "passw0rd",
        "changeme",
        "change_me",
        "secret",
        "admin",
        "root",
        "test",
        "dev",
        "default",
        "123456",
    }
)
MIN_PASSWORD_LEN = 12


def password_of(url: str) -> str:
    """The password inside a connection URL ("" if it has none)."""
    return urlsplit(url).password or ""


def with_password(url: str, password: str) -> str:
    """``url`` with ``password`` as its password, unless it already carries one.

    Redis and the executors get the password as a separate setting (so env files stay
    host-independent); this joins the two for the client library.
    """
    if not password or password_of(url):
        return url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    netloc = f"{quote(parts.username or '', safe='')}:{quote(password, safe='')}@{host}"
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def weakness(password: str) -> str | None:
    """Why ``password`` is not acceptable, or None."""
    if password.casefold() in WEAK_PASSWORDS:
        return "a well-known default"
    if len(password) < MIN_PASSWORD_LEN:
        return f"shorter than {MIN_PASSWORD_LEN} characters"
    return None
