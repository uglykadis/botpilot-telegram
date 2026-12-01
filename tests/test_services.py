import pytest

from app.services import plans, security, uploads


def test_password_roundtrip():
    h = security.hash_password("correct-horse")
    assert security.verify_password("correct-horse", h)
    assert not security.verify_password("wrong-password", h)
    assert h != security.hash_password("correct-horse")  # соль уникальна


def test_password_too_short():
    with pytest.raises(ValueError):
        security.hash_password("short")


def test_verify_garbage_hash():
    assert not security.verify_password("x", "not-a-hash")


def test_token_roundtrip_and_tamper():
    t = security.create_token(5, 7, "owner")
    p = security.decode_token(t)
    assert p["sub"] == "5" and p["cid"] == 7 and p["role"] == "owner"
    assert security.decode_token(t + "x") is None
    assert security.decode_token("garbage") is None


def test_token_expired():
    t = security.create_token(1, 1, "owner", ttl_minutes=-1)
    assert security.decode_token(t) is None


def test_plan_limits():
    plans.ensure_count_limit("start", "bots", 0)
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_count_limit("start", "bots", 1)
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_feature("start", "video")
    plans.ensure_feature("business", "video")
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_feature("business", "multi_business")
    with pytest.raises(plans.PlanLimitError):
        plans.get_plan("nope")


def test_storage_limit():
    mb = 1024 * 1024
    plans.ensure_storage("start", 99 * mb, 1 * mb)
    with pytest.raises(plans.PlanLimitError):
        plans.ensure_storage("start", 99 * mb, 2 * mb)


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
EXE = b"MZ\x90\x00" + b"\0" * 20


def test_upload_accepts_png_and_hides_original_name():
    c = uploads.check_upload(PNG, 1000)
    assert c.kind == "image" and c.stored_name.endswith(".png") and len(c.stored_name) > 20


def test_upload_rejects_wrong_signature():
    with pytest.raises(uploads.UploadError):
        uploads.check_upload(EXE, 1000)  # даже если назвали .jpg — смотрим на содержимое


def test_upload_size_limits():
    with pytest.raises(uploads.UploadError):
        uploads.check_upload(PNG, 9 * 1024 * 1024)
    with pytest.raises(uploads.UploadError):
        uploads.check_upload(PNG, 0)


def test_mp4_detected():
    assert uploads.check_upload(b"\0\0\0\x18ftypmp42" + b"\0" * 8, 5000).kind == "video"
