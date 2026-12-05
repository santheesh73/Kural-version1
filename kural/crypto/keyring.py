"""Versioned key material loaded from env (base64). Never from the repo.

Format: "1:<b64>,2:<b64>". The highest version is used for new operations; all
versions remain available for decrypt/verify so keys can be rotated.
"""

from __future__ import annotations

import base64
import binascii

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from kural.core.errors import ConfigError


class KeyRing:
    def __init__(self, keys: dict[int, bytes]) -> None:
        if not keys:
            raise ConfigError("key ring is empty")
        self._keys = dict(keys)

    @classmethod
    def parse(cls, spec: str, *, expected_len: int | None = None) -> KeyRing:
        keys: dict[int, bytes] = {}
        for part in filter(None, (p.strip() for p in spec.split(","))):
            ver_s, _, b64 = part.partition(":")
            try:
                ver = int(ver_s)
                raw = base64.b64decode(b64, validate=True)
            except (ValueError, binascii.Error) as e:
                raise ConfigError("malformed key ring entry") from e
            if expected_len is not None and len(raw) != expected_len:
                raise ConfigError(f"key v{ver} has wrong length")
            keys[ver] = raw
        return cls(keys)

    @property
    def current_version(self) -> int:
        return max(self._keys)

    def get(self, version: int) -> bytes:
        try:
            return self._keys[version]
        except KeyError as e:
            raise ConfigError(f"unknown key version {version}") from e

    def versions(self) -> list[int]:
        return sorted(self._keys)


def ed25519_private(ring: KeyRing, version: int | None = None) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(ring.get(version or ring.current_version))


def ed25519_public(ring: KeyRing, version: int) -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(ring.get(version))
