"""Статистика компании. Агрегация выполняется в Python — одинаково работает на SQLite и PostgreSQL."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.utils import WEEKDAYS, from_utc, now_local
from app.models.entities import Booking, Client, Event, Item, Order


async def _count(session: AsyncSession, model, company_id: int) -> int:
    q = select(func.count()).select_from(model).where(model.company_id == company_id)
    return (await session.execute(q)).scalar_one()


async def build(session: AsyncSession, company_id: int, days: int) -> dict:
    """Сводка за последние `days` дней (7 или 30)."""
    since = datetime.now(timezone.utc) - timedelta(days=days + 1)

    def recent(model):
        return select(model).where(model.company_id == company_id, model.created_at >= since)

    clients = list((await session.execute(recent(Client))).scalars())
    bookings = list((await session.execute(recent(Booking))).scalars())
    orders = list((await session.execute(recent(Order))).scalars())
    events_n = (await session.execute(
        select(func.count()).select_from(Event).where(Event.company_id == company_id, Event.created_at >= since)
    )).scalar_one()

    today = now_local().date()
    start_day = today - timedelta(days=days - 1)

    def in_period(dt):
        return start_day <= from_utc(dt).date() <= today

    clients = [c for c in clients if in_period(c.created_at)]
    bookings = [b for b in bookings if in_period(b.created_at)]
    orders = [o for o in orders if in_period(o.created_at)]

    # цены и названия для топа и выручки
    item_ids = {b.item_id for b in bookings} | {o.item_id for o in orders}
    items = {}
    if item_ids:
        rows = (await session.execute(select(Item).where(Item.company_id == company_id, Item.id.in_(item_ids)))).scalars()
        items = {i.id: i for i in rows}

    revenue = sum((o.total for o in orders if o.status != "cancelled"), Decimal(0))
    revenue += sum((items[b.item_id].price for b in bookings if b.status == "done" and b.item_id in items), Decimal(0))

    per_day: dict = {}
    for i in range(days):
        d = start_day + timedelta(days=i)
        per_day[d] = {"bookings": 0, "orders": 0}
    for b in bookings:
        per_day[from_utc(b.created_at).date()]["bookings"] += 1
    for o in orders:
        per_day[from_utc(o.created_at).date()]["orders"] += 1
    peak = max([v["bookings"] + v["orders"] for v in per_day.values()] + [1])
    series = [{
        "label": f"{WEEKDAYS[d.weekday()]}" if days <= 7 else f"{d:%d.%m}",
        "date": f"{d:%d.%m}", "bookings": v["bookings"], "orders": v["orders"],
        "h_b": round(v["bookings"] / peak * 100), "h_o": round(v["orders"] / peak * 100),
    } for d, v in per_day.items()]

    top = Counter()
    for b in bookings:
        top[b.item_id] += 1
    for o in orders:
        top[o.item_id] += o.quantity
    top_items = [{"title": items[i].title, "count": c} for i, c in top.most_common(5) if i in items]

    done = sum(1 for b in bookings if b.status in ("confirmed", "done"))
    cancelled = sum(1 for b in bookings if b.status == "cancelled")
    return {
        "days": days,
        "clients_total": await _count(session, Client, company_id),
        "bookings_total": await _count(session, Booking, company_id),
        "orders_total": await _count(session, Order, company_id),
        "new_clients": len(clients), "bookings": len(bookings), "orders": len(orders),
        "revenue": revenue, "events": events_n, "series": series, "top_items": top_items,
        "confirmed": done, "cancelled": cancelled,
        "confirm_rate": round(done / len(bookings) * 100) if bookings else 0,
    }


async def recent_events(session: AsyncSession, company_id: int, limit: int = 10):
    q = select(Event).where(Event.company_id == company_id).order_by(Event.id.desc()).limit(limit)
    return list((await session.execute(q)).scalars())
