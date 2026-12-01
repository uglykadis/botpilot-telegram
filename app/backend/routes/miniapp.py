"""Telegram Mini App бота: каталог (публично) и запись/заказы/мои записи (по подписи initData).
Страница открывается кнопкой в боте по адресу {PUBLIC_URL}/miniapp/{id бота}."""
from __future__ import annotations

import logging
from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.ui import templates
from app.bot import keyboards as kb
from app.bot import services
from app.bot.manager import manager
from app.bot.utils import (TZ, day_to_int, esc, fmt_dt, fmt_price, int_to_day, normalize_phone, now_local)
from app.database.session import get_session
from app.models.entities import Bot as BotRow
from app.models.entities import Item, MediaFile
from app.services import ratelimit
from app.services.crypto import decrypt
from app.services.events import log_event
from app.services.webapp import verify_init_data

log = logging.getLogger(__name__)
router = APIRouter(prefix="/miniapp/{bot_id}", tags=["miniapp"])
MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm"}


async def get_cfg(bot_id: int, session: AsyncSession = Depends(get_session)) -> BotRow:
    cfg = await session.get(BotRow, bot_id)
    if not cfg or not cfg.is_published:
        raise HTTPException(404, "Приложение недоступно")
    return cfg


def _tg_user(cfg: BotRow, init_data: str):
    token = decrypt(cfg.token_encrypted)
    data = verify_init_data(init_data, token) if token else None
    if not data or "user" not in data:
        raise HTTPException(401, "Откройте приложение через Telegram")
    u = data["user"]
    return SimpleNamespace(id=u["id"], first_name=str(u.get("first_name", ""))[:60], last_name=str(u.get("last_name", ""))[:60])


def _throttle(request: Request) -> None:
    ip = request.client.host if request.client else "?"
    if not ratelimit.allow(f"mini:{ip}", limit=60, window=60):
        raise HTTPException(429, "Слишком много запросов. Подождите минуту.")


class AuthIn(BaseModel):
    init_data: str = Field(max_length=8192)


class BookIn(AuthIn):
    item_id: int
    ts: int
    phone: str = Field(default="", max_length=40)


class OrderIn(AuthIn):
    item_id: int
    qty: int = Field(ge=1, le=5)
    phone: str = Field(default="", max_length=40)


class CancelIn(AuthIn):
    booking_id: int


async def _ensure_phone(session, client, raw: str) -> None:
    if client.phone:
        return
    phone = normalize_phone(raw)
    if not phone:
        raise HTTPException(422, "Укажите телефон, например +7 999 123-45-67")
    await services.set_phone(session, client, phone)


# ---------- страница ----------
@router.get("", include_in_schema=False)
async def app_page(request: Request, cfg: BotRow = Depends(get_cfg)):
    return templates.TemplateResponse(request, "miniapp.html", {"cfg": cfg})


# ---------- публичный каталог ----------
@router.get("/api/catalog")
async def catalog(cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    cats = await services.list_categories(session, cfg)
    items = await services.list_items(session, cfg)
    media = {}
    for m in (await session.execute(select(MediaFile).where(MediaFile.company_id == cfg.company_id,
                                                            MediaFile.item_id.in_([i.id for i in items] or [0]))
                                    .order_by(MediaFile.id))).scalars():
        media.setdefault(m.item_id, []).append({"id": m.id, "kind": m.kind, "url": f"/miniapp/{cfg.id}/media/{m.id}"})
    gallery = [{"id": m.id, "url": f"/miniapp/{cfg.id}/media/{m.id}"} for m in await services.gallery_media(session, cfg, 30)]
    return {
        "bot": {"title": cfg.title, "welcome": cfg.welcome_text, "description": cfg.description, "phone": cfg.phone,
                "address": cfg.address, "hours": cfg.work_hours},
        "categories": [{"id": c.id, "title": c.title} for c in cats],
        "items": [{"id": i.id, "title": i.title, "description": i.description, "kind": i.kind,
                   "category_id": i.category_id, "price": fmt_price(i.price), "duration": i.duration_min,
                   "media": media.get(i.id, [])} for i in items],
        "gallery": gallery,
    }


@router.get("/media/{media_id}")
async def media_file(media_id: int, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    """Публично отдаются только фото/видео активных позиций этого бота и фото галереи."""
    from app.backend.routes.panel_media import _path  # тот же путь хранения

    m = (await session.execute(select(MediaFile).where(MediaFile.id == media_id, MediaFile.company_id == cfg.company_id))).scalar_one_or_none()
    allowed = False
    if m and m.item_id:
        allowed = (await session.execute(select(Item.id).where(Item.id == m.item_id, Item.bot_id == cfg.id,
                                                               Item.is_active.is_(True)))).first() is not None
    elif m and m.gallery:
        allowed = True
    if not m or not allowed or not _path(m).is_file():
        raise HTTPException(404, "Файл не найден")
    ext = m.stored_name.rsplit(".", 1)[-1]
    return FileResponse(_path(m), media_type=MIME.get(ext, "application/octet-stream"),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=3600"})


# ---------- свободное время ----------
@router.get("/api/days")
async def days(cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    return [{"day": day_to_int(d), "label": f"{d:%d.%m}", "weekday": ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")[d.weekday()]}
            for d in await services.available_days(session, cfg)]


@router.get("/api/slots")
async def slots(day: int, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    try:
        d = int_to_day(day)
    except ValueError:
        raise HTTPException(422, "Неверная дата") from None
    return [{"ts": int(s.timestamp()), "label": f"{s:%H:%M}"} for s in await services.free_slots(session, cfg, d)]


# ---------- действия клиента (нужна подпись Telegram) ----------
@router.post("/api/book")
async def book(data: BookIn, request: Request, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    _throttle(request)
    user = _tg_user(cfg, data.init_data)
    item = await services.get_item(session, cfg, data.item_id)
    if not item or item.kind != "service":
        raise HTTPException(404, "Услуга недоступна")
    client = await services.get_or_create_client(session, cfg, user)
    await _ensure_phone(session, client, data.phone)
    start = datetime.fromtimestamp(data.ts, TZ)
    if not await services.slot_is_available(session, cfg, start):
        raise HTTPException(409, "Это время уже занято. Выберите другое.")
    booking = await services.create_booking(session, cfg, client, item, start)
    await log_event(session, cfg.company_id, "booking", f"Запись из приложения: {client.name} — {item.title}, {fmt_dt(start)}")
    owner = cfg.owner_chat_id
    if owner:
        await manager.send(cfg.id, owner, f"🆕 Новая запись №{booking.id} (приложение)\n\n{esc(item.title)}\n🗓 {fmt_dt(start)}\n"
                                          f"👤 {esc(client.name)}\n📞 {esc(client.phone)}", kb.owner_kb(booking.id))
    await manager.send(cfg.id, user.id, f"✅ Вы записаны!\n\n{esc(item.title)}\n🗓 {fmt_dt(start)}\n\nМы подтвердим запись и напомним за 2 часа.")
    return {"ok": True, "booking_id": booking.id, "when": fmt_dt(start)}


@router.post("/api/order")
async def order(data: OrderIn, request: Request, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    _throttle(request)
    user = _tg_user(cfg, data.init_data)
    item = await services.get_item(session, cfg, data.item_id)
    if not item or item.kind != "product":
        raise HTTPException(404, "Товар недоступен")
    client = await services.get_or_create_client(session, cfg, user)
    await _ensure_phone(session, client, data.phone)
    o = await services.create_order(session, cfg, client, item, data.qty)
    await log_event(session, cfg.company_id, "order", f"Заказ из приложения №{o.id}: {client.name} — {item.title} × {o.quantity}")
    if cfg.owner_chat_id:
        await manager.send(cfg.id, cfg.owner_chat_id, f"🛒 <b>Новый заказ №{o.id}</b> (приложение)\n\n{esc(item.title)} × {o.quantity}\n"
                                                      f"Итого: {fmt_price(o.total)}\n👤 {esc(client.name)}\n📞 {esc(client.phone)}")
    await manager.send(cfg.id, user.id, f"✅ Заказ №{o.id} оформлен!\n\n{esc(item.title)} × {o.quantity}\nИтого: {fmt_price(o.total)}")
    return {"ok": True, "order_id": o.id, "total": fmt_price(o.total)}


@router.post("/api/my")
async def my_bookings(data: AuthIn, request: Request, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    _throttle(request)
    user = _tg_user(cfg, data.init_data)
    client = await services.get_or_create_client(session, cfg, user)
    rows = await services.upcoming_bookings(session, cfg, client)
    return {"bookings": [{"id": b.id, "title": t, "when": fmt_dt(b.starts_at), "status": b.status} for b, t in rows],
            "phone": client.phone}


@router.post("/api/cancel")
async def cancel(data: CancelIn, request: Request, cfg: BotRow = Depends(get_cfg), session: AsyncSession = Depends(get_session)):
    _throttle(request)
    user = _tg_user(cfg, data.init_data)
    client = await services.get_or_create_client(session, cfg, user)
    row = await services.get_booking(session, cfg, data.booking_id, client.id)
    if not row or row[0].status not in services.ACTIVE:
        raise HTTPException(404, "Запись не найдена")
    b, item, _ = row
    await services.set_booking_status(session, b, "cancelled")
    await log_event(session, cfg.company_id, "booking_cancel", f"Отмена записи №{b.id}: {client.name}")
    if cfg.owner_chat_id:
        await manager.send(cfg.id, cfg.owner_chat_id, f"❌ Клиент отменил запись №{b.id}\n{esc(item.title)}\n🗓 {fmt_dt(b.starts_at)}\n👤 {esc(client.name)} {esc(client.phone)}")
    return {"ok": True}
