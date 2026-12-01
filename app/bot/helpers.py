"""Отправка медиа, редактирование сообщений, уведомления владельцу, обработчик ошибок."""
from __future__ import annotations

import logging
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import (CallbackQuery, ErrorEvent, FSInputFile, InlineKeyboardMarkup,
                           InputMediaPhoto, Message)

from app.config import settings
from app.models.entities import MediaFile

log = logging.getLogger(__name__)


def media_path(m: MediaFile) -> Path:
    # stored_name генерируется сервером (случайный hex), поэтому выход за каталог невозможен
    return settings.media_dir / str(m.company_id) / m.stored_name


def media_source(m: MediaFile):
    if m.telegram_file_id:
        return m.telegram_file_id
    p = media_path(m)
    if p.is_file():
        return FSInputFile(p)
    log.warning("Файл медиа отсутствует на диске: %s", p)
    return None


async def send_photo(bot: Bot, chat_id: int, m: MediaFile, caption: str | None = None,
                     kb: InlineKeyboardMarkup | None = None) -> bool:
    src = media_source(m)
    if src is None:
        return False
    try:
        sent = await bot.send_photo(chat_id, src, caption=caption, reply_markup=kb)
    except TelegramBadRequest:
        if m.telegram_file_id:  # file_id мог устареть — пробуем с диска
            m.telegram_file_id = None
            return await send_photo(bot, chat_id, m, caption, kb)
        log.exception("Не удалось отправить фото %s", m.id)
        return False
    if not m.telegram_file_id:
        m.telegram_file_id = sent.photo[-1].file_id
    return True


async def send_video(bot: Bot, chat_id: int, m: MediaFile, caption: str | None = None,
                     kb: InlineKeyboardMarkup | None = None) -> bool:
    src = media_source(m)
    if src is None:
        return False
    try:
        sent = await bot.send_video(chat_id, src, caption=caption, reply_markup=kb, supports_streaming=True)
    except TelegramBadRequest:
        if m.telegram_file_id:
            m.telegram_file_id = None
            return await send_video(bot, chat_id, m, caption, kb)
        log.exception("Не удалось отправить видео %s", m.id)
        return False
    if not m.telegram_file_id and sent.video:
        m.telegram_file_id = sent.video.file_id
    return True


async def send_photo_group(bot: Bot, chat_id: int, items: list[MediaFile]) -> None:
    media = []
    for m in items[:10]:
        src = media_source(m)
        if src is not None:
            media.append(InputMediaPhoto(media=src))
    if len(media) == 1:
        await bot.send_photo(chat_id, media[0].media)
    elif media:
        await bot.send_media_group(chat_id, media)


async def show(cb: CallbackQuery, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    """Редактирует сообщение с кнопкой; если нельзя (например, это фото) — отправляет новое."""
    if isinstance(cb.message, Message):
        try:
            await cb.message.edit_text(text, reply_markup=kb)
            return
        except TelegramBadRequest as e:
            if "not modified" in str(e):
                return
    await cb.bot.send_message(cb.from_user.id, text, reply_markup=kb)


async def say(cb: CallbackQuery, text: str, kb=None) -> None:
    await cb.bot.send_message(cb.from_user.id, text, reply_markup=kb)


def owner_chat(cfg) -> int | None:
    return cfg.owner_chat_id or settings.owner_chat_id


async def notify_owner(bot: Bot, cfg, text: str, kb: InlineKeyboardMarkup | None = None) -> Message | None:
    chat = owner_chat(cfg)
    if not chat:
        log.warning("OWNER_CHAT_ID не задан — уведомление владельцу не отправлено")
        return None
    try:
        return await bot.send_message(chat, text, reply_markup=kb)
    except TelegramAPIError:
        log.exception("Не удалось уведомить владельца (он должен нажать /start у бота)")
        return None


async def on_error(event: ErrorEvent) -> bool:
    log.exception("Ошибка при обработке обновления", exc_info=event.exception)
    upd = event.update
    try:
        if upd.callback_query:
            await upd.callback_query.answer("Что-то пошло не так. Попробуйте ещё раз.", show_alert=True)
        elif upd.message:
            await upd.message.answer("Что-то пошло не так. Попробуйте ещё раз или нажмите /menu.")
    except TelegramAPIError:
        pass
    return True
