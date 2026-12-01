import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from app.services.webapp import verify_init_data

TOKEN = "123456789:AAEhBOweik6ad5PLqpGxaaaaaaaaaaaaaaa"


def make(user=None, token=TOKEN, auth_date=None, tamper=False):
    params = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAH123",
              "user": json.dumps(user or {"id": 42, "first_name": "Иван"}, ensure_ascii=False)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    params["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        params["user"] = json.dumps({"id": 999})
    return urlencode(params)


def test_valid():
    d = verify_init_data(make(), TOKEN)
    assert d and d["user"]["id"] == 42 and d["user"]["first_name"] == "Иван"


def test_wrong_token_and_tamper():
    assert verify_init_data(make(), "999:other") is None
    assert verify_init_data(make(tamper=True), TOKEN) is None


def test_expired_and_garbage():
    assert verify_init_data(make(auth_date=int(time.time()) - 90000), TOKEN) is None
    assert verify_init_data("", TOKEN) is None
    assert verify_init_data("a=b", TOKEN) is None
    assert verify_init_data("x" * 9000, TOKEN) is None
    assert verify_init_data(make(), "") is None
