"""Тарифы и ограничения. Цены — ЗАГЛУШКИ (DEMO) до подключения платёжного провайдера."""
from __future__ import annotations

from dataclasses import dataclass


class PlanLimitError(Exception):
    """Действие недоступно на текущем тарифе."""


@dataclass(frozen=True)
class Plan:
    code: str
    title: str
    price_rub: int  # DEMO
    max_bots: int
    max_staff: int
    max_media_mb: int
    gallery: bool
    video: bool
    analytics: str  # "basic" | "advanced"
    multi_business: bool
    priority_support: bool


PLANS: dict[str, Plan] = {
    "start": Plan("start", "START", 0, 1, 1, 100, False, False, "basic", False, False),
    "business": Plan("business", "BUSINESS", 1490, 1, 5, 2000, True, True, "advanced", False, False),
    "pro": Plan("pro", "PRO", 3990, 5, 25, 20000, True, True, "advanced", True, True),
}


def get_plan(code: str) -> Plan:
    try:
        return PLANS[code]
    except KeyError:
        raise PlanLimitError(f"Неизвестный тариф: {code}") from None


def ensure_count_limit(plan_code: str, resource: str, current: int) -> None:
    """resource: 'bots' | 'staff'. Бросает PlanLimitError, если лимит исчерпан."""
    plan = get_plan(plan_code)
    limit = {"bots": plan.max_bots, "staff": plan.max_staff}[resource]
    if current >= limit:
        raise PlanLimitError(f"Лимит тарифа {plan.title}: {resource} — {limit}")


def ensure_feature(plan_code: str, feature: str) -> None:
    """feature: 'gallery' | 'video' | 'multi_business'."""
    plan = get_plan(plan_code)
    if not getattr(plan, feature):
        raise PlanLimitError(f"Функция «{feature}» недоступна на тарифе {plan.title}")


def ensure_storage(plan_code: str, used_bytes: int, new_bytes: int) -> None:
    plan = get_plan(plan_code)
    if used_bytes + new_bytes > plan.max_media_mb * 1024 * 1024:
        raise PlanLimitError(f"Превышен лимит хранилища тарифа {plan.title}: {plan.max_media_mb} МБ")
