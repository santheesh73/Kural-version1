"""Generate dev keys into .env.local (gitignored). Never commit the output.

Usage: python scripts/gen_keys.py [--out .env.local] [--force | --add-missing]

--add-missing appends only keys that are not in the file yet, so adding a new key type
never rotates (and silently invalidates) the existing ones.
"""

from __future__ import annotations

import argparse
import base64
import os
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _ed() -> tuple[str, str]:
    k = Ed25519PrivateKey.generate()
    priv = k.private_bytes_raw()
    pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(priv).decode(), base64.b64encode(pub).decode()


def _vapid() -> tuple[str, str]:
    """Web Push (RFC 8292) P-256 key pair: raw private scalar + uncompressed point, b64url."""
    k = ec.generate_private_key(ec.SECP256R1())
    priv = k.private_numbers().private_value.to_bytes(32, "big")
    pub = k.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    enc = base64.urlsafe_b64encode
    return enc(priv).decode().rstrip("="), enc(pub).decode().rstrip("=")


def generate() -> dict[str, str]:
    g_priv, g_pub = _ed()
    s_priv, s_pub = _ed()
    l_priv, l_pub = _ed()
    v_priv, v_pub = _vapid()
    return {
        "GUARD_SIGNING_KEYS": f"1:{g_priv}",
        "GUARD_PUBLIC_KEYS": f"1:{g_pub}",
        "SKILL_SIGNING_KEY": f"1:{s_priv}",
        "SKILL_PUBLIC_KEYS": f"1:{s_pub}",
        "FIELD_ENCRYPTION_KEYS": f"1:{base64.b64encode(os.urandom(32)).decode()}",
        "AUDIT_PEPPER": secrets.token_urlsafe(32),
        "JWT_SECRET": secrets.token_urlsafe(48),
        # Guardian approval links are signed by the API only (separate key from tokens,
        # so a leaked link key can never mint a confirmation token).
        "GUARDIAN_LINK_KEYS": f"1:{l_priv}",
        "GUARDIAN_LINK_PUBLIC_KEYS": f"1:{l_pub}",
        "VAPID_PRIVATE_KEY": v_priv,
        "VAPID_PUBLIC_KEY": v_pub,
        # Passwords of the least-privilege database roles (kural/db/roles.py, K-01).
        "WORKER_DB_PASSWORD": secrets.token_urlsafe(24),
        "SANDBOX_DB_PASSWORD": secrets.token_urlsafe(24),
        "MAINT_DB_PASSWORD": secrets.token_urlsafe(24),
        **_service_passwords(),
    }


def _service_passwords() -> dict[str, str]:
    """Postgres and Redis passwords (audits K-09, K-07): generated, never a default.

    Hex, so they are safe inside a URL and a shell. There are TWO Postgres logins. The API's
    (``kural_api``, an ordinary role that owns nothing) is what ``PGPASSWORD`` and
    ``DATABASE_URL`` carry in ``.env.local``. The schema OWNER's (``POSTGRES_PASSWORD``) goes
    only to ``.env.postgres``, the database container's file, and is used by the migration step:
    it is deliberately NOT written to ``.env.local``, which the API container reads.
    ``DATABASE_URL`` below is for a native (non-Docker) dev setup.
    """
    owner, redis = secrets.token_hex(24), secrets.token_hex(24)
    api = secrets.token_hex(24)
    return {
        "POSTGRES_PASSWORD": owner,
        "API_DB_PASSWORD": api,
        "PGPASSWORD": api,
        "DATABASE_URL": f"postgresql+asyncpg://kural_api:{api}@localhost:5432/kural",
        "REDIS_PASSWORD": redis,
    }


# Never written to .env.local: the API must not be able to read the schema owner's password.
OWNER_ONLY: tuple[str, ...] = ("POSTGRES_PASSWORD",)


# What each non-API process may be given, and nothing more (audit K-01). Compose hands a
# container ONLY its own file, never .env.local, so the JWT secret, the Guard and skill
# private keys and the provider keys are physically absent from the executor.
PROCESS_ENV: dict[str, tuple[str, tuple[str, ...]]] = {
    # file -> (database role, secrets copied from .env.local)
    ".env.worker": (
        "worker",
        (
            "FIELD_ENCRYPTION_KEYS",
            "AUDIT_PEPPER",
            "GUARD_PUBLIC_KEYS",
            "SKILL_PUBLIC_KEYS",
            "REDIS_PASSWORD",
        ),
    ),
    ".env.sandbox": ("sandbox", ("AUDIT_PEPPER", "REDIS_PASSWORD")),
    ".env.maint": ("maint", ("AUDIT_PEPPER", "REDIS_PASSWORD")),
}
# Services that need exactly one password and nothing else (K-09): the Redis server and the
# beat scheduler (broker only), and the Postgres server (its owner password).
SERVICE_ENV: dict[str, tuple[str, ...]] = {
    ".env.redis": ("REDIS_PASSWORD",),
    ".env.postgres": ("POSTGRES_PASSWORD",),
}
DB_HOST = "postgres:5432"  # the compose service (internal-only backend network)


def process_env_files(keys: dict[str, str], directory: Path) -> list[Path]:
    """Write .env.worker / .env.sandbox / .env.maint from the full key set."""
    written = []
    for name, (role, names) in PROCESS_ENV.items():
        pw = keys[f"{role.upper()}_DB_PASSWORD"]
        # The URL (role, host) is in docker-compose.yml, where it overrides any DATABASE_URL a
        # shared .env carries; only the password lives here, read by the driver as PGPASSWORD.
        lines = [f"PGPASSWORD={pw}\n"]
        lines += [f"{n}={keys[n]}\n" for n in names]
        path = directory / name
        path.write_text("".join(lines))
        path.chmod(0o600)
        written.append(path)
    for name, names in SERVICE_ENV.items():
        path = directory / name
        if name == ".env.postgres" and (path.exists() or "POSTGRES_PASSWORD" not in keys):
            continue  # the database's own password is never rotated or invented after the fact
        path.write_text("".join(f"{n}={keys[n]}\n" for n in names))
        path.chmod(0o600)
        written.append(path)
    return written


def read_env(path: Path) -> dict[str, str]:
    out = {}
    for ln in path.read_text().splitlines():
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, _, v = ln.partition("=")
            out[k.strip()] = v.strip()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".env.local")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--force", action="store_true")
    g.add_argument("--add-missing", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    keys = generate()
    if out.exists() and a.add_missing:
        old = read_env(out)
        folder = out.resolve().parent
        # An older .env.local carried the schema owner's password (and its PGPASSWORD and
        # DATABASE_URL). Keep that password where the database container reads it, take it out
        # of the file the API reads, and point the API's own variables at its own role (K-07).
        owner = old.pop("POSTGRES_PASSWORD", "")
        if owner:
            pg = folder / ".env.postgres"
            if not pg.exists():
                pg.write_text(f"POSTGRES_PASSWORD={owner}\n")
                pg.chmod(0o600)
            api = old.get("API_DB_PASSWORD") or keys["API_DB_PASSWORD"]
            old.update(
                {
                    "API_DB_PASSWORD": api,
                    "PGPASSWORD": api,
                    "DATABASE_URL": f"postgresql+asyncpg://kural_api:{api}@localhost:5432/kural",
                }
            )
        new = {k: v for k, v in keys.items() if k not in old and k not in OWNER_ONLY}
        out.write_text("".join(f"{k}={v}\n" for k, v in {**old, **new}.items()))
        out.chmod(0o600)
        process_env_files({**old, **new}, folder)
        print(f"added {len(new)} missing key(s) to {out}: {', '.join(new) or 'none'}")
        return 0
    if out.exists() and not a.force:
        print(f"{out} exists; use --force to overwrite or --add-missing", file=sys.stderr)
        return 1
    out.write_text("".join(f"{k}={v}\n" for k, v in keys.items() if k not in OWNER_ONLY))
    out.chmod(0o600)
    process_env_files(keys, out.resolve().parent)
    print(f"wrote dev keys to {out} and the per-process env files next to it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
