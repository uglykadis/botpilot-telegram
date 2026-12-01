"""Клиенты, записи и заказы."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, check_csrf, page_principal, redirect
from app.backend.ui import page
from app.bot.manager import manager
from app.bot.utils import esc, fmt_dt, fmt_price, now_local
from app.database.session import get_session
from app.models.entities import Booking, Client, Item, Order

log = logging.getLogger(__name__)
router = APIRouter(prefix="/app", tags=["panel"])
BOOKING_STATUSES = {"new": "Новая", "confirmed": "Подтверждена", "done": "Выполнена", "cancelled": "Отменена"}
ORDER_STATUSES = {"new": "Новый", "confirmed": "Подтверждён", "done": "Выполнен", "cancelled": "Отменён"}


async def _counts(session, model, company_id):
    q = select(model.client_id, func.count()).where(model.company_id == company_id).group_by(model.client_id)
    return {cid: n for cid, n in (await session.execute(q)).all()}


@router.get("/clients")
async def clients_page(request: Request, q: str = "", p: Principal = Depends(page_principal),
                       session: AsyncSession = Depends(get_session)):
    query = select(Client).where(Client.company_id == p.company_id)
    q = q.strip()[:60]
    if q:
        like = f"%{q}%"
        query = query.where(Client.name.ilike(like) | Client.phone.ilike(like))
    clients = list((await session.execute(query.order_by(Client.id.desc()).limit(200))).scalars())
    return await page(request, session, p, "clients.html", "/app/clients", clients=clients, q=q,
                      b_n=await _counts(session, Booking, p.company_id), o_n=await _counts(session, Order, p.company_id))


@router.get("/bookings")
async def bookings_page(request: Request, tab: str = "bookings", p: Principal = Depends(page_principal),
                        session: AsyncSession = Depends(get_session)):
    tab = "orders" if tab == "orders" else "bookings"
    now = now_local()
    upcoming = past = orders = []
    if tab == "bookings":
        base = (select(Booking, Item.title, Client.name, Client.phone)
                .join(Item, Item.id == Booking.item_id).join(Client, Client.id == Booking.client_id)
                .where(Booking.company_id == p.company_id))
        upcoming = (await session.execute(base.where(Booking.starts_at >= now).order_by(Booking.starts_at).limit(100))).all()
        past = (await session.execute(base.where(Booking.starts_at < now).order_by(Booking.starts_at.desc()).limit(50))).all()
    else:
        q = (select(Order, Item.title, Client.name, Client.phone)
             .join(Item, Item.id == Order.item_id).join(Client, Client.id == Order.client_id)
             .where(Order.company_id == p.company_id).order_by(Order.id.desc()).limit(100))
        orders = (await session.execute(q)).all()
    return await page(request, session, p, "bookings.html", "/app/bookings", tab=tab, upcoming=upcoming, past=past,
                      orders=orders, b_status=BOOKING_STATUSES, o_status=ORDER_STATUSES)


async def _notify_client(client: Client, text: str) -> None:
    try:
        await manager.send(client.bot_id, client.telegram_id, text)
    except Exception:  # noqa: BLE001
        log.warning("Не удалось уведомить клиента %s", client.id)


@router.post("/bookings/{booking_id}/status")
async def booking_status(booking_id: int, request: Request, csrf: str = Form(""), status: str = Form(""),
                         p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)  # менять статусы могут все сотрудники
    if status not in BOOKING_STATUSES:
        raise HTTPException(400, "Неверный статус")
    row = (await session.execute(select(Booking, Item, Client).join(Item, Item.id == Booking.item_id)
                                 .join(Client, Client.id == Booking.client_id)
                                 .where(Booking.id == booking_id, Booking.company_id == p.company_id))).first()
    if not row:
        raise HTTPException(404, "Запись не найдена")
    b, item, client = row
    changed = b.status != status
    b.status = status
    await session.commit()
    if changed and status == "confirmed":
        await _notify_client(client, f"✅ Ваша запись подтверждена\n\n{esc(item.title)}\n🗓 {fmt_dt(b.starts_at)}")
    elif changed and status == "cancelled":
        await _notify_client(client, f"❌ К сожалению, запись отменена\n\n{esc(item.title)}\n🗓 {fmt_dt(b.starts_at)}")
    return redirect("/app/bookings", msg=f"Запись №{b.id}: {BOOKING_STATUSES[status].lower()}")


@router.post("/orders/{order_id}/status")
async def order_status(order_id: int, request: Request, csrf: str = Form(""), status: str = Form(""),
                       p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    if status not in ORDER_STATUSES:
        raise HTTPException(400, "Неверный статус")
    row = (await session.execute(select(Order, Item, Client).join(Item, Item.id == Order.item_id)
                                 .join(Client, Client.id == Order.client_id)
                                 .where(Order.id == order_id, Order.company_id == p.company_id))).first()
    if not row:
        raise HTTPException(404, "Заказ не найден")
    o, item, client = row
    changed = o.status != status
    o.status = status
    await session.commit()
    if changed and status in ("confirmed", "done", "cancelled"):
        await _notify_client(client, f"🛒 Заказ №{o.id} ({esc(item.title)}, {fmt_price(o.total)}): {ORDER_STATUSES[status].lower()}")
    return redirect("/app/bookings?tab=orders", msg=f"Заказ №{o.id}: {ORDER_STATUSES[status].lower()}")
