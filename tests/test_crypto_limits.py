import pytest

from app.services import plans


def test_crypto_roundtrip():
    crypto = pytest.importorskip("cryptography")  # noqa: F841
    from app.services import crypto

    token = "123456789:AAEhBOweik6ad5PLqpGxaaaaaaaaaaaaaaa"
    enc = crypto.encrypt(token)
    assert enc != token and token not in enc
    assert crypto.decrypt(enc) == token
    assert crypto.decrypt("garbage") is None
    assert crypto.decrypt(None) is None


def test_staff_limits_per_plan():
    plans.ensure_count_limit("business", "staff", 4)
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_count_limit("business", "staff", 5)
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_count_limit("start", "staff", 1)


def test_pro_has_everything():
    for f in ("gallery", "video", "multi_business"):
        plans.ensure_feature("pro", f)
