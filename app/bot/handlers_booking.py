"""Запись (FSM), перенос/отмена, заказы, история, решения владельца."""
from __future__ import annotations

import logging
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot import services
from app.bot.helpers import notify_owner, owner_chat, say, show
from app.bot.states import ContactFlow
from app.services.events import log_event
from app.bot.utils import (DAYS_AHEAD, TZ, esc, fmt_day, fmt_dt, fmt_price, int_to_day, normalize_phone,
                           now_local)

log = logging.getLogger(__name__)
router = Router(name="booking")

STATUS_RU = {"new": "ожидает подтверждения", "confirmed": "подтверждена", "cancelled": "отменена", "done": "выполнена"}


# ---------- выбор услуги ----------
@router.message(F.text == kb.BTN_BOOKING)
async def booking_menu(message: Message, state: FSMContext, session, cfg):
    await state.clear()
    items = await services.list_items(session, cfg, kind="service")
    if not items:
        await message.answer("Онлайн-запись пока недоступна.")
        return
    await message.answer("На какую услугу хотите записаться?", reply_markup=kb.services_kb(items))


@router.callback_query(kb.ItemCb.filter(F.action == "book"))
async def pick_item(cb: CallbackQuery, callback_data: kb.ItemCb, session, cfg):
    await cb.answer()
    item = await services.get_item(session, cfg, callback_data.id)
    if not item or item.kind != "service":
        await say(cb, "Эта услуга недоступна.")
        return
    await _ask_day(cb, session, cfg, item, bid=0)


async def _ask_day(cb, session, cfg, item, bid: int):
    days = await services.available_days(session, cfg, exclude_id=bid or None)
    if not days:
        await say(cb, "На ближайшие дни свободных мест нет. Попробуйте позже или свяжитесь с нами.")
        return
    await say(cb, f"<b>{esc(item.title)}</b>\nВыберите день:", kb.days_kb(item.id, days, bid))


@router.callback_query(kb.DayCb.filter())
async def pick_day(cb: CallbackQuery, callback_data: kb.DayCb, session, cfg):
    await cb.answer()
    item = await services.get_item(session, cfg, callback_data.item_id)
    if not item:
        await say(cb, "Эта услуга недоступна.")
        return
    day = int_to_day(callback_data.day)
    slots = await services.free_slots(session, cfg, day, callback_data.bid or None)
    if not slots:
        await show(cb, "На этот день места закончились. Выберите другой день.")
        return
    await show(cb, f"<b>{esc(item.title)}</b>\n{fmt_day(day)} — выберите время:",
               kb.slots_kb(item.id, slots, callback_data.bid))


@router.callback_query(kb.SlotCb.filter())
async def pick_slot(cb: CallbackQuery, callback_data: kb.SlotCb, session, cfg):
    await cb.answer()
    item = await services.get_item(session, cfg, callback_data.item_id)
    if not item:
        await say(cb, "Эта услуга недоступна.")
        return
    start = datetime.fromtimestamp(callback_data.ts, TZ)
    if not await services.slot_is_available(session, cfg, start, callback_data.bid or None):
        await show(cb, "Это время уже занято. Выберите другое.")
        return
    text = (f"<b>Проверьте запись</b>\n\n{esc(item.title)}\n🗓 {fmt_dt(start)}\n💰 {fmt_price(item.price)}"
            + ("\n\n<i>Перенос существующей записи</i>" if callback_data.bid else ""))
    await show(cb, text, kb.confirm_kb(item.id, callback_data.ts, callback_data.bid))


@router.callback_query(kb.ConfirmCb.filter())
async def confirm(cb: CallbackQuery, callback_data: kb.ConfirmCb, state: FSMContext, session, cfg, bot: Bot):
    await cb.answer()
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    pending = {"kind": "book", "item_id": callback_data.item_id, "ts": callback_data.ts, "bid": callback_data.bid}
    if not client.phone:
        await _ask_phone(cb.bot, cb.from_user.id, state, pending)
        return
    await _finish(bot, cb.from_user.id, session, cfg, client, pending)


# ---------- телефон (нужен один раз) ----------
async def _ask_phone(bot: Bot, chat_id: int, state: FSMContext, pending: dict):
    await state.set_state(ContactFlow.phone)
    await state.update_data(pending=pending)
    await bot.send_message(chat_id, "Для связи нужен номер телефона. Нажмите кнопку или напишите номер "
                                    "(например, +7 999 123-45-67).", reply_markup=kb.contact_kb())


@router.message(StateFilter(ContactFlow.phone), F.contact)
async def phone_contact(message: Message, state: FSMContext, session, cfg, bot: Bot):
    c = message.contact
    if c.user_id and c.user_id != message.from_user.id:  # чужой контакт не принимаем
        await message.answer("Пожалуйста, отправьте свой номер.")
        return
    await _got_phone(message, state, session, cfg, bot, c.phone_number)


@router.message(StateFilter(ContactFlow.phone), F.text)
async def phone_text(message: Message, state: FSMContext, session, cfg, bot: Bot):
    if message.text.strip().lower() == "отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.main_menu(cfg))
        return
    await _got_phone(message, state, session, cfg, bot, message.text)


async def _got_phone(message: Message, state: FSMContext, session, cfg, bot: Bot, raw: str):
    phone = normalize_phone(raw)
    if not phone:
        await message.answer("Не похоже на номер телефона. Пример: +7 999 123-45-67")
        return
    data = await state.get_data()
    pending = data.get("pending")
    await state.clear()
    client = await services.get_or_create_client(session, cfg, message.from_user)
    await services.set_phone(session, client, phone)
    await message.answer("Спасибо! Номер сохранён.", reply_markup=kb.main_menu(cfg))
    if pending:
        await _finish(bot, message.chat.id, session, cfg, client, pending)


async def _finish(bot: Bot, chat_id: int, session, cfg, client, pending: dict):
    if pending["kind"] == "book":
        await _finish_booking(bot, chat_id, session, cfg, client, pending)
    else:
        await _finish_order(bot, chat_id, session, cfg, client, pending)


async def _finish_booking(bot, chat_id, session, cfg, client, p):
    item = await services.get_item(session, cfg, p["item_id"])
    start = datetime.fromtimestamp(p["ts"], TZ)
    bid = p.get("bid") or 0
    if not item:
        await bot.send_message(chat_id, "Услуга недоступна.")
        return
    if not await services.slot_is_available(session, cfg, start, bid or None):
        await bot.send_message(chat_id, "К сожалению, это время только что заняли. Выберите другое: 📅 Запись.")
        return
    if bid:
        row = await services.get_booking(session, cfg, bid, client.id)
        if not row:
            await bot.send_message(chat_id, "Запись не найдена.")
            return
        booking = row[0]
        await services.reschedule(session, booking, start)
        title = "🔁 Запись перенесена"
    else:
        booking = await services.create_booking(session, cfg, client, item, start)
        title = "🆕 Новая запись"
    await log_event(session, cfg.company_id, "booking", f"{title}: {client.name} — {item.title}, {fmt_dt(start)}")
    await bot.send_message(chat_id, f"✅ Вы записаны!\n\n{esc(item.title)}\n🗓 {fmt_dt(start)}\n\n"
                                    "Мы подтвердим запись и напомним за 2 часа.", reply_markup=kb.main_menu(cfg))
    await notify_owner(bot, cfg, f"{title} №{booking.id}\n\n{esc(item.title)}\n🗓 {fmt_dt(start)}\n"
                                 f"👤 {esc(client.name)}\n📞 {esc(client.phone)}", kb.owner_kb(booking.id))


# ---------- мои записи ----------
@router.message(F.text == kb.BTN_MY)
async def my_bookings(message: Message, state: FSMContext, session, cfg):
    await state.clear()
    client = await services.get_or_create_client(session, cfg, message.from_user)
    rows = await services.upcoming_bookings(session, cfg, client)
    text = "<b>Ваши ближайшие записи:</b>" if rows else "Предстоящих записей нет."
    await message.answer(text, reply_markup=kb.bookings_kb(rows))


@router.callback_query(kb.BkCb.filter(F.action == "view"))
async def bk_view(cb: CallbackQuery, callback_data: kb.BkCb, session, cfg):
    await cb.answer()
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    row = await services.get_booking(session, cfg, callback_data.id, client.id)
    if not row:
        await say(cb, "Запись не найдена.")
        return
    b, item, _ = row
    text = f"<b>{esc(item.title)}</b>\n🗓 {fmt_dt(b.starts_at)}\n💰 {fmt_price(item.price)}\nСтатус: {STATUS_RU.get(b.status, b.status)}"
    active = b.status in services.ACTIVE
    await show(cb, text, kb.booking_actions_kb(b.id) if active else None)


@router.callback_query(kb.BkCb.filter(F.action == "cancel"))
async def bk_cancel(cb: CallbackQuery, callback_data: kb.BkCb):
    await cb.answer()
    await show(cb, "Отменить запись?", kb.cancel_confirm_kb(callback_data.id))


@router.callback_query(kb.BkCb.filter(F.action == "cancelyes"))
async def bk_cancel_yes(cb: CallbackQuery, callback_data: kb.BkCb, session, cfg, bot: Bot):
    await cb.answer()
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    row = await services.get_booking(session, cfg, callback_data.id, client.id)
    if not row or row[0].status not in services.ACTIVE:
        await show(cb, "Запись уже отменена или не найдена.")
        return
    b, item, _ = row
    await services.set_booking_status(session, b, "cancelled")
    await log_event(session, cfg.company_id, "booking_cancel", f"Отмена записи №{b.id}: {client.name}")
    await show(cb, "❌ Запись отменена.")
    await notify_owner(bot, cfg, f"❌ Клиент отменил запись №{b.id}\n{esc(item.title)}\n🗓 {fmt_dt(b.starts_at)}\n"
                                 f"👤 {esc(client.name)} {esc(client.phone)}")


@router.callback_query(kb.BkCb.filter(F.action == "move"))
async def bk_move(cb: CallbackQuery, callback_data: kb.BkCb, session, cfg):
    await cb.answer()
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    row = await services.get_booking(session, cfg, callback_data.id, client.id)
    if not row or row[0].status not in services.ACTIVE:
        await say(cb, "Эту запись перенести нельзя.")
        return
    await _ask_day(cb, session, cfg, row[1], bid=row[0].id)


# ---------- заказы ----------
@router.callback_query(kb.ItemCb.filter(F.action == "order"))
async def order_start(cb: CallbackQuery, callback_data: kb.ItemCb, session, cfg):
    await cb.answer()
    item = await services.get_item(session, cfg, callback_data.id)
    if not item or item.kind != "product":
        await say(cb, "Эта позиция недоступна для заказа.")
        return
    await say(cb, f"<b>{esc(item.title)}</b> — {fmt_price(item.price)}\nСколько штук?", kb.qty_kb(item.id))


@router.callback_query(kb.QtyCb.filter())
async def order_qty(cb: CallbackQuery, callback_data: kb.QtyCb, state: FSMContext, session, cfg, bot: Bot):
    await cb.answer()
    if not 1 <= callback_data.qty <= 5:
        return
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    pending = {"kind": "order", "item_id": callback_data.item_id, "qty": callback_data.qty}
    if not client.phone:
        await _ask_phone(cb.bot, cb.from_user.id, state, pending)
        return
    await _finish(bot, cb.from_user.id, session, cfg, client, pending)


async def _finish_order(bot, chat_id, session, cfg, client, p):
    item = await services.get_item(session, cfg, p["item_id"])
    if not item or item.kind != "product":
        await bot.send_message(chat_id, "Позиция недоступна.")
        return
    order = await services.create_order(session, cfg, client, item, p["qty"])
    await log_event(session, cfg.company_id, "order", f"Заказ №{order.id}: {client.name} — {item.title} × {order.quantity}")
    await bot.send_message(chat_id, f"✅ Заказ №{order.id} оформлен!\n\n{esc(item.title)} × {order.quantity}\n"
                                    f"Итого: {fmt_price(order.total)}\n\nМы свяжемся с вами для подтверждения.",
                           reply_markup=kb.main_menu(cfg))
    await notify_owner(bot, cfg, f"🛒 <b>Новый заказ №{order.id}</b>\n\n{esc(item.title)} × {order.quantity}\n"
                                 f"Итого: {fmt_price(order.total)}\n👤 {esc(client.name)}\n📞 {esc(client.phone)}")


@router.callback_query(kb.Menu.filter(F.action == "orders"))
async def history(cb: CallbackQuery, session, cfg):
    await cb.answer()
    client = await services.get_or_create_client(session, cfg, cb.from_user)
    orders = await services.order_history(session, cfg, client)
    past = await services.booking_history(session, cfg, client)
    lines = ["<b>История</b>"]
    if orders:
        lines.append("\n🛒 Заказы:")
        lines += [f"№{o.id} · {esc(t)} × {o.quantity} · {fmt_price(o.total)}" for o, t in orders]
    if past:
        lines.append("\n📅 Прошедшие записи:")
        lines += [f"{fmt_dt(b.starts_at)} · {esc(t)} · {STATUS_RU.get(b.status, b.status)}" for b, t in past]
    if not orders and not past:
        lines.append("\nПока пусто.")
    await say(cb, "\n".join(lines))


# ---------- решение владельца ----------
@router.callback_query(kb.OwnerCb.filter())
async def owner_decision(cb: CallbackQuery, callback_data: kb.OwnerCb, session, cfg, bot: Bot):
    if cb.from_user.id != owner_chat(cfg):
        await cb.answer("Нет доступа", show_alert=True)
        return
    row = await services.get_booking(session, cfg, callback_data.id)
    if not row:
        await cb.answer("Запись не найдена", show_alert=True)
        return
    b, item, client = row
    status = "confirmed" if callback_data.action == "ok" else "cancelled"
    await services.set_booking_status(session, b, status)
    await cb.answer("Готово")
    await show(cb, f"Запись №{b.id}: {STATUS_RU[status]}\n{esc(item.title)} · {fmt_dt(b.starts_at)}\n"
                   f"{esc(client.name)} {esc(client.phone)}")
    mark = "✅ Ваша запись подтверждена" if status == "confirmed" else "❌ К сожалению, запись отклонена"
    try:
        await bot.send_message(client.telegram_id, f"{mark}\n\n{esc(item.title)}\n🗓 {fmt_dt(b.starts_at)}")
    except Exception:  # noqa: BLE001 — клиент мог заблокировать бота
        log.warning("Не удалось уведомить клиента %s", client.telegram_id)
