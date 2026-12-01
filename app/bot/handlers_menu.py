"""Главное меню, каталог, галерея, О компании, Контакты, Поддержка."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot import services
from app.bot.helpers import (notify_owner, owner_chat, say, send_photo, send_photo_group, send_video, show)
from app.bot.states import SupportFlow
from app.bot.utils import esc, fmt_price
from app.services.events import log_event

log = logging.getLogger(__name__)
router = Router(name="menu")


def card_text(item) -> str:
    parts = [f"<b>{esc(item.title)}</b>"]
    if item.description:
        parts.append(esc(item.description))
    line = f"💰 {fmt_price(item.price)}"
    if item.kind == "service" and item.duration_min:
        line += f"   ⏱ {item.duration_min} мин"
    parts.append(line)
    return "\n\n".join(parts)


# ---------- старт и служебные команды ----------
@router.message(CommandStart())
@router.message(Command("menu"))
async def start(message: Message, state: FSMContext, session, cfg):
    await state.clear()
    await services.get_or_create_client(session, cfg, message.from_user)
    await message.answer(f"<b>{esc(cfg.title)}</b>\n\n{esc(cfg.welcome_text)}", reply_markup=kb.main_menu(cfg))


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext, cfg):
    await state.clear()
    await message.answer("Отменено.", reply_markup=kb.main_menu(cfg))


@router.message(Command("myid"))
async def myid(message: Message):
    await message.answer(f"Ваш Telegram id: <code>{message.from_user.id}</code>\n"
                         "Укажите его в .env как OWNER_CHAT_ID, чтобы получать заявки.")


@router.message(Command("help"))
async def help_(message: Message, cfg):
    await message.answer("Пользуйтесь кнопками меню внизу. /menu — главное меню, /cancel — отмена действия.",
                         reply_markup=kb.main_menu(cfg))


# ---------- О компании / Контакты ----------
@router.message(F.text == kb.BTN_ABOUT)
async def about(message: Message, state: FSMContext, cfg):
    await state.clear()
    text = f"<b>{esc(cfg.title)}</b>\n\n{esc(cfg.description) if cfg.description else 'Описание пока не добавлено.'}"
    await message.answer(text)


@router.message(F.text == kb.BTN_CONTACTS)
async def contacts(message: Message, state: FSMContext, cfg):
    await state.clear()
    lines = ["<b>Контакты</b>"]
    lines.append(f"📞 {esc(cfg.phone)}" if cfg.phone else "📞 Телефон не указан")
    lines.append(f"📍 {esc(cfg.address)}" if cfg.address else "📍 Адрес не указан")
    lines.append(f"🕒 {esc(cfg.work_hours)}" if cfg.work_hours else "🕒 Часы работы не указаны")
    await message.answer("\n".join(lines))


# ---------- Каталог ----------
@router.message(F.text == kb.BTN_CATALOG)
async def catalog(message: Message, state: FSMContext, session, cfg):
    await state.clear()
    cats = await services.list_categories(session, cfg)
    if cats:
        await message.answer("Выберите раздел:", reply_markup=kb.categories_kb(cats))
        return
    await _send_items_list(message.answer, session, cfg, None)


async def _send_items_list(send, session, cfg, category_id):
    items = await services.list_items(session, cfg, category_id or None)
    if not items:
        await send("Здесь пока ничего нет.")
        return
    await send("Выберите позицию:", reply_markup=kb.items_kb(items))


@router.callback_query(kb.Menu.filter(F.action == "catalog"))
async def catalog_cb(cb: CallbackQuery, session, cfg):
    await cb.answer()
    cats = await services.list_categories(session, cfg)
    if cats:
        await say(cb, "Выберите раздел:", kb.categories_kb(cats))
    else:
        items = await services.list_items(session, cfg)
        await say(cb, "Выберите позицию:" if items else "Здесь пока ничего нет.", kb.items_kb(items, back=False) if items else None)


@router.callback_query(kb.Cat.filter())
async def category(cb: CallbackQuery, callback_data: kb.Cat, session, cfg):
    await cb.answer()
    items = await services.list_items(session, cfg, callback_data.id or None)
    if not items:
        await show(cb, "В этом разделе пока пусто.", kb.categories_kb(await services.list_categories(session, cfg)))
        return
    await show(cb, "Выберите позицию:", kb.items_kb(items))


@router.callback_query(kb.ItemCb.filter(F.action == "view"))
async def item_view(cb: CallbackQuery, callback_data: kb.ItemCb, session, cfg, bot: Bot):
    await cb.answer()
    item = await services.get_item(session, cfg, callback_data.id)
    if not item:
        await say(cb, "Эта позиция больше недоступна.")
        return
    chat = cb.from_user.id
    media = await services.item_media(session, cfg, item.id)
    images = [m for m in media if m.kind == "image"]
    videos = [m for m in media if m.kind == "video"]
    text, markup = card_text(item), kb.item_kb(item)

    if len(images) == 1 and not videos and len(text) <= 1000:
        if not await send_photo(bot, chat, images[0], caption=text, kb=markup):
            await bot.send_message(chat, text, reply_markup=markup)
    else:
        if images:
            await send_photo_group(bot, chat, images)
        for v in videos[:1]:
            await send_video(bot, chat, v)
        await bot.send_message(chat, text, reply_markup=markup)
    await session.commit()  # сохранить кеш telegram_file_id


# ---------- Галерея ----------
@router.message(F.text == kb.BTN_GALLERY)
async def gallery(message: Message, state: FSMContext, session, cfg, bot: Bot):
    await state.clear()
    media = await services.gallery_media(session, cfg)
    if not media:
        await message.answer("Галерея пока пуста.")
        return
    await send_photo_group(bot, message.chat.id, media)


# ---------- Поддержка ----------
@router.message(F.text == kb.BTN_SUPPORT)
async def support(message: Message, state: FSMContext, cfg):
    await state.clear()
    if not owner_chat(cfg):
        await message.answer("Поддержка сейчас недоступна. Свяжитесь с нами по контактам из раздела «📍 Контакты».")
        return
    await state.set_state(SupportFlow.message)
    await message.answer("Напишите ваш вопрос одним сообщением — мы ответим. /cancel — отмена.")


@router.message(StateFilter(SupportFlow.message))
async def support_message(message: Message, state: FSMContext, session, cfg, bot: Bot):
    client = await services.get_or_create_client(session, cfg, message.from_user)
    u = message.from_user
    who = f"{esc(client.name or 'Клиент')}" + (f" (@{esc(u.username)})" if u.username else "")
    head = await notify_owner(bot, cfg, f"💬 <b>Вопрос от клиента</b>\n{who}\nid: <code>{u.id}</code>"
                              + (f"\n📞 {esc(client.phone)}" if client.phone else ""))
    if head is None:
        await message.answer("Не удалось отправить сообщение. Попробуйте позже.", reply_markup=kb.main_menu(cfg))
    else:
        try:
            await message.copy_to(head.chat.id)
        except Exception:  # noqa: BLE001 — вложение не критично
            log.exception("Не удалось скопировать сообщение поддержки")
        await log_event(session, cfg.company_id, "support", f"Вопрос от клиента {client.name}")
        await message.answer("✅ Сообщение отправлено. Мы свяжемся с вами.", reply_markup=kb.main_menu(cfg))
    await state.clear()
