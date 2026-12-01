"""Простое ограничение частоты попыток (в памяти процесса) — защита входа от подбора пароля."""
from __future__ import annotations

import time
from collections import defaultdict

_hits: dict[str, list[float]] = defaultdict(list)


def allow(key: str, limit: int = 8, window: int = 300) -> bool:
    now = time.monotonic()
    recent = [t for t in _hits[key] if now - t < window]
    if len(recent) >= limit:
        _hits[key] = recent
        return False
    recent.append(now)
    _hits[key] = recent
    return True


def reset(key: str) -> None:
    _hits.pop(key, None)
