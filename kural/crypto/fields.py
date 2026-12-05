"""Field-level encryption: AES-256-GCM with HKDF-derived per-field subkeys.

Why per-field subkeys: a ciphertext copied from one column into another fails
authentication (field name is both HKDF info and AEAD associated data).
Ciphertext format: "v<ver>.<base64url(nonce||ct||tag)>".
"""

from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from kural.core.errors import KuralError
from kural.crypto.keyring import KeyRing


class DecryptError(KuralError):
    pass


class FieldCipher:
    def __init__(self, ring: KeyRing) -> None:
        self._ring = ring

    def _subkey(self, version: int, field: str) -> bytes:
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b"kural-field-v1",
            info=b"field:" + field.encode(),
        ).derive(self._ring.get(version))

    @property
    def current_version(self) -> int:
        return self._ring.current_version

    def encrypt(self, field: str, plaintext: str) -> str:
        ver = self._ring.current_version
        nonce = os.urandom(12)
        ct = AESGCM(self._subkey(ver, field)).encrypt(nonce, plaintext.encode(), field.encode())
        return f"v{ver}." + base64.urlsafe_b64encode(nonce + ct).decode()

    def decrypt(self, field: str, ciphertext: str) -> str:
        try:
            ver_s, _, body = ciphertext.partition(".")
            ver = int(ver_s.removeprefix("v"))
            raw = base64.urlsafe_b64decode(body)
            pt = AESGCM(self._subkey(ver, field)).decrypt(raw[:12], raw[12:], field.encode())
        except (ValueError, InvalidTag) as e:
            raise DecryptError("field decryption failed") from e
        return pt.decode()

    def key_version_of(self, ciphertext: str) -> int:
        return int(ciphertext.partition(".")[0].removeprefix("v"))

    def rotate(self, field: str, ciphertext: str) -> str:
        """Re-encrypt under the current key version."""
        return self.encrypt(field, self.decrypt(field, ciphertext))


def encrypt_field(cipher: FieldCipher, name: str, plaintext: str) -> str:
    return cipher.encrypt(name, plaintext)


def decrypt_field(cipher: FieldCipher, name: str, ciphertext: str) -> str:
    return cipher.decrypt(name, ciphertext)
