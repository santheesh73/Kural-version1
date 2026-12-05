from __future__ import annotations

import pytest

from kural.core.errors import SkillSignatureError, SkillValidationError
from kural.crypto.signing import sign_skill
from kural.skills.loader import load_verified
from tests.conftest import ed_pair

ACL = {"practice.kural.local"}


def test_signed_skill_loads(bill_yaml, skill_keys) -> None:
    priv, pub = skill_keys
    ls = load_verified(bill_yaml, sign_skill(bill_yaml, priv), pub, ACL)
    assert ls.skill.id == "practice_bill_status"


def test_comment_whitespace_changes_ok(bill_yaml, skill_keys) -> None:
    priv, pub = skill_keys
    sig = sign_skill(bill_yaml, priv)
    load_verified("# extra comment\n" + bill_yaml + "\n\n", sig, pub, ACL)


def test_unsigned_rejected(bill_yaml, skill_keys) -> None:
    with pytest.raises(SkillSignatureError, match="unsigned"):
        load_verified(bill_yaml, None, skill_keys[1], ACL)


def test_tampered_rejected(bill_yaml, skill_keys) -> None:
    priv, pub = skill_keys
    sig = sign_skill(bill_yaml, priv)
    tampered = bill_yaml.replace("practice.kural.local:8081/bill", "practice.kural.local:8081/x")
    with pytest.raises(SkillSignatureError):
        load_verified(tampered, sig, pub, ACL)


def test_wrong_key_rejected(bill_yaml, skill_keys) -> None:
    other_priv, _ = ed_pair()
    with pytest.raises(SkillSignatureError):
        load_verified(bill_yaml, sign_skill(bill_yaml, other_priv), skill_keys[1], ACL)


def test_garbage_signature_rejected(bill_yaml, skill_keys) -> None:
    with pytest.raises(SkillSignatureError):
        load_verified(bill_yaml, "1:not-base64!!", skill_keys[1], ACL)


def test_host_missing_from_proxy_acl(bill_yaml, skill_keys) -> None:
    priv, pub = skill_keys
    with pytest.raises(SkillValidationError, match="egress ACL"):
        load_verified(bill_yaml, sign_skill(bill_yaml, priv), pub, {"other.host"})
