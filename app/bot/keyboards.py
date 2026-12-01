from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

from app.bot.utils import fmt_day, fmt_dt, fmt_price, int_to_day
from app.config import settings

BTN_CATALOG = "🛍 Каталог"
BTN_BOOKING = "📅 Запись"
BTN_GALLERY = "🖼 Галерея"
BTN_ABOUT = "ℹ️ О компании"
BTN_CONTACTS = "📍 Контакты"
BTN_SUPPORT = "💬 Поддержка"
BTN_MY = "📋 Мои записи"
BTN_APP = "🌐 Открыть приложение"
MENU_TEXTS = {BTN_CATALOG, BTN_BOOKING, BTN_GALLERY, BTN_ABOUT, BTN_CONTACTS, BTN_SUPPORT, BTN_MY}


class Menu(CallbackData, prefix="m"):
    action: str  # catalog | orders


class Cat(CallbackData, prefix="c"):
    id: int  # 0 = все


class ItemCb(CallbackData, prefix="i"):
    id: int
    action: str  # view | book | order


class DayCb(CallbackData, prefix="d"):
    item_id: int
    day: int  # YYYYMMDD
    bid: int  # id переносимой записи, 0 = новая


class SlotCb(CallbackData, prefix="s"):
    item_id: int
    ts: int  # unix-время начала
    bid: int


class ConfirmCb(CallbackData, prefix="ok"):
    item_id: int
    ts: int
    bid: int


class QtyCb(CallbackData, prefix="q"):
    item_id: int
    qty: int


class BkCb(CallbackData, prefix="b"):
    id: int
    action: str  # view | cancel | cancelyes | move


class OwnerCb(CallbackData, prefix="o"):
    id: int
    action: str  # ok | no


def miniapp_url(cfg) -> str | None:
    """Адрес Mini App бота. Telegram принимает только https."""
    if cfg is not None and settings.public_url.startswith("https://"):
        return f"{settings.public_url}/miniapp/{cfg.id}"
    return None


def main_menu(cfg=None) -> ReplyKeyboardMarkup:
    b = ReplyKeyboardBuilder()
    url = miniapp_url(cfg)
    if url:
        b.add(KeyboardButton(text=BTN_APP, web_app=WebAppInfo(url=url)))
    for t in (BTN_CATALOG, BTN_BOOKING, BTN_GALLERY, BTN_ABOUT, BTN_CONTACTS, BTN_SUPPORT, BTN_MY):
        b.button(text=t)
    b.adjust(*((1, 2, 2, 2, 1) if url else (2, 2, 2, 1)))
    return b.as_markup(resize_keyboard=True)


def contact_kb() -> ReplyKeyboardMarkup:
    b = ReplyKeyboardBuilder()
    b.add(KeyboardButton(text="📱 Отправить мой номер", request_contact=True))
    b.add(KeyboardButton(text="Отмена"))
    b.adjust(1)
    return b.as_markup(resize_keyboard=True, one_time_keyboard=True)


def categories_kb(categories) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for c in categories:
        b.button(text=c.title, callback_data=Cat(id=c.id))
    b.button(text="Все позиции", callback_data=Cat(id=0))
    b.adjust(1)
    return b.as_markup()


def items_kb(items, back: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for it in items:
        b.button(text=f"{it.title} — {fmt_price(it.price)}", callback_data=ItemCb(id=it.id, action="view"))
    if back:
        b.button(text="⬅️ Назад", callback_data=Menu(action="catalog"))
    b.adjust(1)
    return b.as_markup()


def services_kb(items) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for it in items:
        b.button(text=f"{it.title} — {fmt_price(it.price)}", callback_data=ItemCb(id=it.id, action="book"))
    b.adjust(1)
    return b.as_markup()


def item_kb(item) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if item.kind == "service":
        b.button(text="📅 Записаться", callback_data=ItemCb(id=item.id, action="book"))
    else:
        b.button(text="🛒 Заказать", callback_data=ItemCb(id=item.id, action="order"))
    b.button(text="⬅️ Каталог", callback_data=Menu(action="catalog"))
    b.adjust(1)
    return b.as_markup()


def days_kb(item_id: int, days, bid: int = 0) -> InlineKeyboardMarkup:
    from app.bot.utils import day_to_int

    b = InlineKeyboardBuilder()
    for d in days:
        b.button(text=fmt_day(d), callback_data=DayCb(item_id=item_id, day=day_to_int(d), bid=bid))
    b.adjust(3)
    return b.as_markup()


def slots_kb(item_id: int, slots, bid: int = 0) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for s in slots:
        b.button(text=f"{s:%H:%M}", callback_data=SlotCb(item_id=item_id, ts=int(s.timestamp()), bid=bid))
    b.adjust(4)
    return b.as_markup()


def confirm_kb(item_id: int, ts: int, bid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Подтвердить", callback_data=ConfirmCb(item_id=item_id, ts=ts, bid=bid))
    b.button(text="✖️ Отмена", callback_data=Menu(action="catalog"))
    b.adjust(2)
    return b.as_markup()


def qty_kb(item_id: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for q in range(1, 6):
        b.button(text=str(q), callback_data=QtyCb(item_id=item_id, qty=q))
    b.adjust(5)
    return b.as_markup()


def bookings_kb(rows) -> InlineKeyboardMarkup:
    """rows: [(Booking, title)]"""
    b = InlineKeyboardBuilder()
    for bk, title in rows:
        b.button(text=f"{fmt_dt(bk.starts_at)} · {title}", callback_data=BkCb(id=bk.id, action="view"))
    b.button(text="🧾 История заказов", callback_data=Menu(action="orders"))
    b.adjust(1)
    return b.as_markup()


def booking_actions_kb(bid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🔁 Перенести", callback_data=BkCb(id=bid, action="move"))
    b.button(text="❌ Отменить запись", callback_data=BkCb(id=bid, action="cancel"))
    b.adjust(1)
    return b.as_markup()


def cancel_confirm_kb(bid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="Да, отменить", callback_data=BkCb(id=bid, action="cancelyes"))
    b.button(text="Нет", callback_data=BkCb(id=bid, action="view"))
    b.adjust(2)
    return b.as_markup()


def owner_kb(bid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="✅ Подтвердить", callback_data=OwnerCb(id=bid, action="ok"))
    b.button(text="❌ Отклонить", callback_data=OwnerCb(id=bid, action="no"))
    b.adjust(2)
    return b.as_markup()
