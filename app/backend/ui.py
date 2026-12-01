"""Общие элементы веб-панели: шаблоны, фильтры, меню, сборка контекста страницы."""
from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, csrf_for
from app.bot.utils import fmt_dt, fmt_price, from_utc, to_local
from app.models.entities import Company
from app.services.plans import PLANS, get_plan

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
templates = Jinja2Templates(directory=str(FRONTEND / "templates"))

templates.env.filters["price"] = fmt_price
templates.env.filters["dt"] = fmt_dt                                   # время записи (местное)
templates.env.filters["utc_dt"] = lambda d: f"{from_utc(d):%d.%m.%Y %H:%M}"  # created_at (UTC в БД)
templates.env.filters["mb"] = lambda b: f"{(b or 0) / 1024 / 1024:.1f}"

NAV = [
    ("/app", "Главная", "🏠"),
    ("/app/bots", "Мои боты", "🤖"),
    ("/app/clients", "Клиенты", "👥"),
    ("/app/bookings", "Записи", "📅"),
    ("/app/items", "Товары и услуги", "🛍"),
    ("/app/media", "Медиа", "🖼"),
    ("/app/analytics", "Аналитика", "📊"),
    ("/app/settings", "Настройки", "⚙️"),
    ("/app/subscription", "Подписка", "💳"),
]

ROLE_RU = {"owner": "Владелец", "manager": "Менеджер", "staff": "Сотрудник"}


async def page(request: Request, session: AsyncSession, p: Principal, template: str, active: str,
               status_code: int = 200, **ctx):
    company = await session.get(Company, p.company_id)
    base = {
        "company": company, "plan": get_plan(company.plan), "plans": PLANS, "role": p.role,
        "role_ru": ROLE_RU, "can_edit": p.role in ("owner", "manager"), "is_owner": p.role == "owner",
        "csrf": csrf_for(request), "nav": NAV, "active": active,
        "msg": request.query_params.get("msg"), "err": request.query_params.get("err"),
    }
    base.update(ctx)
    return templates.TemplateResponse(request, template, base, status_code=status_code)
