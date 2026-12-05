"""Generate dev keys into .env.local (gitignored). Never commit the output.

Usage: python scripts/gen_keys.py [--out .env.local] [--force]
"""

from __future__ import annotations

import argparse
import base64
import os
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _ed() -> tuple[str, str]:
    k = Ed25519PrivateKey.generate()
    priv = k.private_bytes_raw()
    pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(priv).decode(), base64.b64encode(pub).decode()


def generate() -> dict[str, str]:
    g_priv, g_pub = _ed()
    s_priv, s_pub = _ed()
    return {
        "GUARD_SIGNING_KEYS": f"1:{g_priv}",
        "GUARD_PUBLIC_KEYS": f"1:{g_pub}",
        "SKILL_SIGNING_KEY": f"1:{s_priv}",
        "SKILL_PUBLIC_KEYS": f"1:{s_pub}",
        "FIELD_ENCRYPTION_KEYS": f"1:{base64.b64encode(os.urandom(32)).decode()}",
        "AUDIT_PEPPER": secrets.token_urlsafe(32),
        "JWT_SECRET": secrets.token_urlsafe(48),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=".env.local")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists() and not a.force:
        print(f"{out} exists; use --force to overwrite", file=sys.stderr)
        return 1
    out.write_text("".join(f"{k}={v}\n" for k, v in generate().items()))
    out.chmod(0o600)
    print(f"wrote dev keys to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
