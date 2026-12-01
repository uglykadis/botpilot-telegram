"""Проверка подписи данных Telegram Mini App (initData).
Документация Telegram: secret = HMAC_SHA256(key="WebAppData", msg=bot_token);
hash = HMAC_SHA256(key=secret, msg=data_check_string)."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


def verify_init_data(init_data: str, bot_token: str, max_age: int = 86400, now: float | None = None) -> dict | None:
    """Возвращает словарь параметров (поле `user` уже разобрано) или None, если подпись неверна/устарела."""
    if not init_data or not bot_token or len(init_data) > 8192:
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    params = dict(pairs)
    received = params.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        auth_date = int(params.get("auth_date", "0"))
    except ValueError:
        return None
    if (now if now is not None else time.time()) - auth_date > max_age:
        return None
    if "user" in params:
        try:
            params["user"] = json.loads(params["user"])
        except ValueError:
            return None
        if not isinstance(params["user"], dict) or not isinstance(params["user"].get("id"), int):
            return None
    return params
