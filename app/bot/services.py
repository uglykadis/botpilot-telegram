"""Запросы бота к БД. КАЖДЫЙ запрос фильтруется по cfg.company_id (изоляция компаний)."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.utils import DAYS_AHEAD, TZ, now_local, parse_hours, slot_times, to_local
from app.models.entities import Booking, Category, Client, Event, Item, MediaFile, Order

ACTIVE = ("new", "confirmed")


async def get_or_create_client(session: AsyncSession, cfg, tg_user) -> Client:
    q = select(Client).where(Client.company_id == cfg.company_id, Client.bot_id == cfg.id,
                             Client.telegram_id == tg_user.id)
    client = (await session.execute(q)).scalar_one_or_none()
    name = " ".join(filter(None, [tg_user.first_name, tg_user.last_name]))[:120]
    if client is None:
        client = Client(company_id=cfg.company_id, bot_id=cfg.id, telegram_id=tg_user.id, name=name)
        session.add(client)
        session.add(Event(company_id=cfg.company_id, kind="client", text=f"Новый клиент: {name or tg_user.id}"[:255]))
        await session.commit()
    elif name and client.name != name:
        client.name = name
        await session.commit()
    return client


async def set_phone(session: AsyncSession, client: Client, phone: str) -> None:
    client.phone = phone
    await session.commit()


# ---------- каталог ----------
async def list_categories(session, cfg) -> list[Category]:
    q = select(Category).where(Category.company_id == cfg.company_id, Category.bot_id == cfg.id) \
        .order_by(Category.position, Category.id)
    return list((await session.execute(q)).scalars())


async def list_items(session, cfg, category_id: int | None = None, kind: str | None = None) -> list[Item]:
    q = select(Item).where(Item.company_id == cfg.company_id, Item.bot_id == cfg.id, Item.is_active.is_(True))
    if category_id:
        q = q.where(Item.category_id == category_id)
    if kind:
        q = q.where(Item.kind == kind)
    return list((await session.execute(q.order_by(Item.id).limit(30))).scalars())


async def get_item(session, cfg, item_id: int) -> Item | None:
    q = select(Item).where(Item.id == item_id, Item.company_id == cfg.company_id,
                           Item.bot_id == cfg.id, Item.is_active.is_(True))
    return (await session.execute(q)).scalar_one_or_none()


async def item_media(session, cfg, item_id: int) -> list[MediaFile]:
    q = select(MediaFile).where(MediaFile.company_id == cfg.company_id, MediaFile.item_id == item_id) \
        .order_by(MediaFile.id)
    return list((await session.execute(q)).scalars())


async def gallery_media(session, cfg, limit: int = 10) -> list[MediaFile]:
    q = select(MediaFile).where(MediaFile.company_id == cfg.company_id, MediaFile.kind == "image",
                                MediaFile.gallery.is_not(None)).order_by(MediaFile.id).limit(limit)
    return list((await session.execute(q)).scalars())


# ---------- запись ----------
async def busy_slots(session, cfg, day, exclude_id: int | None = None) -> set[datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=TZ)
    q = select(Booking).where(Booking.company_id == cfg.company_id, Booking.status.in_(ACTIVE),
                              Booking.starts_at >= start, Booking.starts_at < start + timedelta(days=1))
    if exclude_id:
        q = q.where(Booking.id != exclude_id)
    return {to_local(b.starts_at) for b in (await session.execute(q)).scalars()}


async def free_slots(session, cfg, day, exclude_id: int | None = None) -> list[datetime]:
    return slot_times(day, now_local(), await busy_slots(session, cfg, day, exclude_id), parse_hours(cfg.work_hours))


async def available_days(session, cfg, exclude_id: int | None = None):
    today = now_local().date()
    days = []
    for i in range(DAYS_AHEAD):
        d = today + timedelta(days=i)
        if await free_slots(session, cfg, d, exclude_id):
            days.append(d)
    return days


async def slot_is_available(session, cfg, start: datetime, exclude_id: int | None = None) -> bool:
    """Защита от подделанных callback и гонок: слот проверяется заново перед сохранением."""
    start = to_local(start)
    if start.minute or start.second or start.hour not in parse_hours(cfg.work_hours):
        return False
    if not 0 <= (start.date() - now_local().date()).days < DAYS_AHEAD:
        return False
    return start in await free_slots(session, cfg, start.date(), exclude_id)


async def create_booking(session, cfg, client: Client, item: Item, start: datetime) -> Booking:
    b = Booking(company_id=cfg.company_id, client_id=client.id, item_id=item.id, starts_at=to_local(start), status="new")
    session.add(b)
    await session.commit()
    return b


async def get_booking(session, cfg, booking_id: int, client_id: int | None = None):
    """Возвращает (Booking, Item, Client) или None. Компания проверяется всегда."""
    q = select(Booking, Item, Client).join(Item, Item.id == Booking.item_id) \
        .join(Client, Client.id == Booking.client_id) \
        .where(Booking.id == booking_id, Booking.company_id == cfg.company_id)
    if client_id:
        q = q.where(Booking.client_id == client_id)
    row = (await session.execute(q)).first()
    return tuple(row) if row else None


async def upcoming_bookings(session, cfg, client: Client):
    q = select(Booking, Item.title).join(Item, Item.id == Booking.item_id) \
        .where(Booking.company_id == cfg.company_id, Booking.client_id == client.id,
               Booking.status.in_(ACTIVE), Booking.starts_at >= now_local()) \
        .order_by(Booking.starts_at).limit(10)
    return [(b, t) for b, t in (await session.execute(q)).all()]


async def set_booking_status(session, booking: Booking, status: str) -> None:
    booking.status = status
    await session.commit()


async def reschedule(session, booking: Booking, start: datetime) -> None:
    booking.starts_at = to_local(start)
    booking.status = "new"
    await session.commit()


# ---------- заказы ----------
async def create_order(session, cfg, client: Client, item: Item, qty: int) -> Order:
    o = Order(company_id=cfg.company_id, client_id=client.id, item_id=item.id, quantity=qty,
              total=Decimal(item.price) * qty, status="new")
    session.add(o)
    await session.commit()
    return o


async def order_history(session, cfg, client: Client):
    q = select(Order, Item.title).join(Item, Item.id == Order.item_id) \
        .where(Order.company_id == cfg.company_id, Order.client_id == client.id) \
        .order_by(Order.id.desc()).limit(10)
    return [(o, t) for o, t in (await session.execute(q)).all()]


async def booking_history(session, cfg, client: Client):
    q = select(Booking, Item.title).join(Item, Item.id == Booking.item_id) \
        .where(Booking.company_id == cfg.company_id, Booking.client_id == client.id,
               Booking.starts_at < now_local()).order_by(Booking.starts_at.desc()).limit(5)
    return [(b, t) for b, t in (await session.execute(q)).all()]
