"""Skill signing (Ed25519) over canonical JSON of the parsed YAML.

Signing the *parsed* document (not raw bytes) means whitespace/comment edits
don't matter but any semantic change invalidates the signature.
Signature file format: "<key_version>:<base64 sig>".
"""

from __future__ import annotations

import base64
import binascii

import yaml
from cryptography.exceptions import InvalidSignature

from kural.core.canonical import canonical_json
from kural.core.errors import SkillSignatureError
from kural.crypto.keyring import KeyRing, ed25519_private, ed25519_public


def canonical_skill_bytes(yaml_text: str) -> bytes:
    return canonical_json(yaml.safe_load(yaml_text))


def sign_skill(yaml_text: str, private_ring: KeyRing) -> str:
    ver = private_ring.current_version
    sig = ed25519_private(private_ring, ver).sign(canonical_skill_bytes(yaml_text))
    return f"{ver}:{base64.b64encode(sig).decode()}"


def verify_skill(yaml_text: str, signature: str, public_ring: KeyRing) -> None:
    try:
        ver_s, _, b64 = signature.strip().partition(":")
        sig = base64.b64decode(b64, validate=True)
        ed25519_public(public_ring, int(ver_s)).verify(sig, canonical_skill_bytes(yaml_text))
    except (InvalidSignature, ValueError, binascii.Error, Exception) as e:
        raise SkillSignatureError("skill signature invalid") from e


# The explore registry (official domains) is signed with the same key, over a different
# envelope, so a registry signature can never pass as a skill's and vice versa.
def canonical_registry_bytes(yaml_text: str) -> bytes:
    return canonical_json({"kural_explore_registry": yaml.safe_load(yaml_text)})


def sign_registry(yaml_text: str, private_ring: KeyRing) -> str:
    ver = private_ring.current_version
    sig = ed25519_private(private_ring, ver).sign(canonical_registry_bytes(yaml_text))
    return f"{ver}:{base64.b64encode(sig).decode()}"


def verify_registry(yaml_text: str, signature: str, public_ring: KeyRing) -> None:
    try:
        ver_s, _, b64 = signature.strip().partition(":")
        sig = base64.b64decode(b64, validate=True)
        ed25519_public(public_ring, int(ver_s)).verify(sig, canonical_registry_bytes(yaml_text))
    except Exception as e:
        raise SkillSignatureError("registry signature invalid") from e
