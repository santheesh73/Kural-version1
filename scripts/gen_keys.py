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
    }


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
        have = {ln.split("=", 1)[0] for ln in out.read_text().splitlines() if "=" in ln}
        new = {k: v for k, v in keys.items() if k not in have}
        with out.open("a") as f:
            f.write("".join(f"{k}={v}\n" for k, v in new.items()))
        out.chmod(0o600)
        print(f"added {len(new)} missing key(s) to {out}: {', '.join(new) or 'none'}")
        return 0
    if out.exists() and not a.force:
        print(f"{out} exists; use --force to overwrite or --add-missing", file=sys.stderr)
        return 1
    out.write_text("".join(f"{k}={v}\n" for k, v in keys.items()))
    out.chmod(0o600)
    print(f"wrote dev keys to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
