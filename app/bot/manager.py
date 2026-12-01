"""Менеджер Telegram-ботов: у каждой компании свой бот; все опубликованные боты работают в одном процессе.
Токены лежат в БД в зашифрованном виде. Сообщения каждого бота обрабатываются общим Dispatcher,
а нужная компания определяется по id бота (DbMiddleware)."""
from __future__ import annotations

import asyncio
import logging
from urllib.request import getproxies

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.types import MenuButtonWebApp, WebAppInfo
from aiogram.exceptions import (TelegramAPIError, TelegramConflictError, TelegramNetworkError,
                                TelegramUnauthorizedError)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from app.bot import handlers_booking, handlers_menu
from app.bot.helpers import on_error
from app.bot.reminders import send_reminders
from app.config import settings
from app.database.session import SessionLocal
from app.models.entities import Bot as BotRow
from app.services.crypto import decrypt

log = logging.getLogger("botpilot.manager")
ALLOWED_UPDATES = ["message", "callback_query"]


class InvalidTokenError(Exception):
    pass


def _proxy() -> str | None:
    """PROXY_URL из .env, иначе системный прокси компьютера."""
    if settings.proxy_url:
        return settings.proxy_url
    p = getproxies()
    return p.get("https") or p.get("http")


def make_session() -> AiohttpSession:
    proxy = _proxy()
    return AiohttpSession(proxy=proxy) if proxy else AiohttpSession()


def make_bot(token: str) -> Bot:
    return Bot(token, session=make_session(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))


class DbMiddleware(BaseMiddleware):
    """На каждое обновление: своя сессия БД и актуальные настройки бота компании (cfg)."""

    def __init__(self, resolve):
        self.resolve = resolve

    async def __call__(self, handler, event, data):
        row_id = self.resolve(data["bot"])
        if row_id is None:
            log.warning("Обновление для неизвестного бота %s — пропущено", data["bot"].id)
            return None
        async with SessionLocal() as session:
            cfg = await session.get(BotRow, row_id)
            if cfg is None:
                log.warning("Бот %s не найден в базе — обновление пропущено", row_id)
                return None
            data["session"], data["cfg"] = session, cfg
            return await handler(event, data)


class BotManager:
    def __init__(self) -> None:
        self.dp: Dispatcher | None = None
        self.bots: dict[int, Bot] = {}              # id строки БД -> Bot
        self.tasks: dict[int, asyncio.Task] = {}
        self.tg_to_row: dict[int, int] = {}         # telegram id бота -> id строки БД
        self.status: dict[int, str] = {}
        self.scheduler: AsyncIOScheduler | None = None

    # ---------- жизненный цикл ----------
    def _ensure_dp(self) -> None:
        if self.dp is None:
            self.dp = Dispatcher()
            self.dp.update.outer_middleware(DbMiddleware(lambda bot: self.tg_to_row.get(bot.id)))
            self.dp.include_router(handlers_menu.router)
            self.dp.include_router(handlers_booking.router)
            self.dp.errors.register(on_error)

    async def start(self) -> None:
        self._ensure_dp()
        async with SessionLocal() as s:
            all_rows = (await s.execute(select(BotRow))).scalars().all()
            rows = [r for r in all_rows if r.is_published]
        log.info("В базе ботов: %s, опубликовано: %s (база: %s)", len(all_rows), len(rows), settings.database_url)
        if all_rows and not rows:
            log.warning("Ни один бот не опубликован: откройте кабинет -> Мои боты -> бот -> «Опубликовать»")
        for row in rows:
            await self.sync(row)
        self.scheduler = AsyncIOScheduler()
        self.scheduler.add_job(self._reminders, "interval", minutes=5)
        self.scheduler.start()
        log.info("BotManager запущен, активных ботов: %s", len(self.tasks))

    async def shutdown(self) -> None:
        if self.scheduler:
            self.scheduler.shutdown(wait=False)
        for row_id in list(self.tasks):
            await self.stop(row_id)

    async def _reminders(self) -> None:
        for row_id, bot in list(self.bots.items()):
            try:
                await send_reminders(bot, row_id)
            except Exception:  # noqa: BLE001
                log.exception("Ошибка напоминаний бота %s", row_id)

    # ---------- запуск/остановка одного бота ----------
    def is_running(self, row_id: int) -> bool:
        t = self.tasks.get(row_id)
        return bool(t and not t.done())

    def state(self, row_id: int) -> str:
        if not self.is_running(row_id):
            return self.status.get(row_id, "Остановлен")
        return self.status.get(row_id, "Запускается…")

    async def sync(self, row: BotRow) -> None:
        """Приводит работу бота в соответствие с настройками: токен задан и опубликован -> запущен."""
        await self.stop(row.id)
        if not row.is_published:
            return
        self._ensure_dp()
        token = decrypt(row.token_encrypted)
        if not token:
            self.status[row.id] = "Токен не расшифровать (сменился SECRET_KEY) — вставьте токен заново и сохраните"
            log.error("Бот %s: токен не расшифрован. Вставьте токен заново в кабинете.", row.id)
            return
        bot = make_bot(token)
        self.bots[row.id] = bot
        self.tg_to_row[bot.id] = row.id
        self.status[row.id] = "Запускается…"
        log.info("Бот %s (@id %s) запускается", row.id, bot.id)
        self.tasks[row.id] = asyncio.create_task(self._poll(bot, row.id), name=f"bot-{row.id}")

    async def stop(self, row_id: int) -> None:
        task = self.tasks.pop(row_id, None)
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        bot = self.bots.pop(row_id, None)
        if bot:
            self.tg_to_row.pop(bot.id, None)
            try:
                await bot.session.close()
            except Exception:  # noqa: BLE001
                pass
        self.status.pop(row_id, None)

    async def _poll(self, bot: Bot, row_id: int) -> None:
        offset, delay = None, 3
        try:
            await bot.delete_webhook(drop_pending_updates=False)
        except TelegramAPIError:
            pass
        if settings.public_url.startswith("https://"):  # кнопка меню чата открывает Mini App
            try:
                await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                    text="Открыть", web_app=WebAppInfo(url=f"{settings.public_url}/miniapp/{row_id}")))
            except TelegramAPIError:
                log.warning("Не удалось установить кнопку меню Mini App для бота %s", row_id)
        while True:
            try:
                updates = await bot.get_updates(offset=offset, timeout=25, allowed_updates=ALLOWED_UPDATES)
                if self.status.get(row_id) != "Работает":
                    log.info("Бот %s подключён к Telegram", row_id)
                self.status[row_id] = "Работает"
                delay = 3
            except TelegramUnauthorizedError:
                self.status[row_id] = "Токен не принят Telegram"
                log.error("Бот %s: токен не принят", row_id)
                return
            except TelegramConflictError:
                self.status[row_id] = "Этот токен уже запущен в другом месте"
                await asyncio.sleep(10)
                continue
            except (TelegramAPIError, OSError) as e:  # включая TelegramNetworkError
                self.status[row_id] = "Нет связи с Telegram (проверьте VPN)"
                log.warning("Бот %s: %s", row_id, e)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
                continue
            for update in updates:
                offset = update.update_id + 1
                log.info("Бот %s: получено обновление %s", row_id, update.update_id)
                try:
                    await self.dp.feed_update(bot, update)
                except Exception:  # noqa: BLE001
                    log.exception("Бот %s: ошибка обработки обновления", row_id)

    # ---------- сервисные операции для веб-панели ----------
    async def verify_token(self, token: str) -> str:
        """Возвращает @username. InvalidTokenError — токен неверный; ConnectionError — нет связи."""
        bot = make_bot(token)
        try:
            me = await bot.get_me()
            return me.username or ""
        except TelegramUnauthorizedError:
            raise InvalidTokenError("Telegram не принял токен") from None
        except (TelegramNetworkError, OSError, asyncio.TimeoutError) as e:
            raise ConnectionError(str(e)) from None
        finally:
            await bot.session.close()

    async def send(self, row_id: int, chat_id: int, text: str, kb=None) -> bool:
        bot = self.bots.get(row_id)
        if not bot or not self.is_running(row_id):
            return False
        try:
            await bot.send_message(chat_id, text, reply_markup=kb)
            return True
        except TelegramAPIError:
            log.warning("Не удалось отправить сообщение chat=%s", chat_id)
            return False


manager = BotManager()
