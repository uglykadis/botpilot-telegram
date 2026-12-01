"""Напоминания клиентам за 2 часа до записи (APScheduler).
Список отправленных хранится в памяти процесса: после перезапуска бота напоминание
может прийти повторно (персистентный флаг появится вместе с миграциями)."""
from __future__ import annotations

import logging
from datetime import timedelta

from aiogram import Bot
from sqlalchemy import select

from app.bot.utils import esc, fmt_dt, now_local
from app.database.session import SessionLocal
from app.models.entities import Booking, Client, Item

log = logging.getLogger(__name__)
_sent: set[int] = set()


async def send_reminders(bot: Bot, bot_row_id: int) -> None:
    now = now_local()
    async with SessionLocal() as session:
        q = (select(Booking, Item.title, Client.telegram_id)
             .join(Item, Item.id == Booking.item_id).join(Client, Client.id == Booking.client_id)
             .where(Client.bot_id == bot_row_id, Booking.status.in_(("new", "confirmed")),
                    Booking.starts_at > now, Booking.starts_at <= now + timedelta(hours=2)))
        for b, title, tg_id in (await session.execute(q)).all():
            if b.id in _sent:
                continue
            _sent.add(b.id)
            try:
                await bot.send_message(tg_id, f"⏰ Напоминаем о записи\n\n{esc(title)}\n🗓 {fmt_dt(b.starts_at)}")
            except Exception:  # noqa: BLE001 — клиент мог заблокировать бота
                log.warning("Напоминание не доставлено: booking=%s", b.id)
