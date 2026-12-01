"""Мои боты + конструктор: настройки, разделы, публикация, тест уведомлений."""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, check_csrf, need_edit, page_principal, redirect
from app.backend.ui import page
from app.bot.keyboards import miniapp_url
from app.bot.manager import InvalidTokenError, manager
from app.bot.seed import fill_demo
from app.bot.utils import parse_hours
from app.config import settings
from app.database.session import get_session
from app.models.entities import Bot as BotRow
from app.models.entities import Category, Company, Item
from app.services.crypto import encrypt
from app.services.events import log_event
from app.services.plans import PlanLimitError, ensure_count_limit

log = logging.getLogger(__name__)
router = APIRouter(prefix="/app/bots", tags=["panel"])
TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,50}$")


async def get_bot_or_404(session: AsyncSession, company_id: int, bot_id: int) -> BotRow:
    row = (await session.execute(select(BotRow).where(BotRow.id == bot_id, BotRow.company_id == company_id))).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Бот не найден")
    return row


async def _check_token(token: str):
    """Возвращает (зашифровать_можно, предупреждение). Бросает ValueError с текстом для пользователя."""
    if not TOKEN_RE.match(token):
        raise ValueError("Токен выглядит неверно. Скопируйте его целиком из @BotFather.")
    try:
        await manager.verify_token(token)
        return None
    except InvalidTokenError:
        raise ValueError("Telegram не принял этот токен. Проверьте его в @BotFather.") from None
    except ConnectionError:
        return "Токен сохранён, но проверить его не удалось: нет связи с Telegram (включите VPN)."


@router.get("")
async def bots_page(request: Request, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    bots = list((await session.execute(select(BotRow).where(BotRow.company_id == p.company_id).order_by(BotRow.id))).scalars())
    states = {b.id: manager.state(b.id) for b in bots}
    return await page(request, session, p, "bots.html", "/app/bots", bots=bots, states=states)


@router.post("/create")
async def bots_create(request: Request, csrf: str = Form(""), title: str = Form(""), token: str = Form(""),
                      demo: str = Form(""), p: Principal = Depends(page_principal),
                      session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    company = await session.get(Company, p.company_id)
    count = (await session.execute(select(func.count()).select_from(BotRow).where(BotRow.company_id == p.company_id))).scalar_one()
    try:
        ensure_count_limit(company.plan, "bots", count)
    except PlanLimitError as e:
        return redirect("/app/bots", err=f"{e}. Перейдите на другой тариф в разделе «Подписка».")
    title = title.strip()
    if not 2 <= len(title) <= 120:
        return redirect("/app/bots", err="Название бота: от 2 до 120 символов")
    token, enc, warn = token.strip(), None, None
    if token:
        try:
            warn = await _check_token(token)
        except ValueError as e:
            return redirect("/app/bots", err=str(e))
        enc = encrypt(token)
    row = BotRow(company_id=p.company_id, title=title, token_encrypted=enc, is_published=False)
    session.add(row)
    await session.flush()
    if demo:
        await fill_demo(session, p.company_id, row.id)
    if enc:  # токен указан — сразу запускаем, чтобы бот отвечал без лишних кнопок
        row.is_published = True
    await session.commit()
    if enc:
        await manager.sync(row)
    await log_event(session, p.company_id, "panel", f"Создан бот «{title}»")
    return redirect(f"/app/bots/{row.id}", msg=warn or ("Бот создан и запущен. Напишите ему /start в Telegram." if enc
                                                          else "Бот создан. Вставьте токен и нажмите «Опубликовать»."))


@router.get("/{bot_id}")
async def bot_edit(bot_id: int, request: Request, p: Principal = Depends(page_principal),
                   session: AsyncSession = Depends(get_session)):
    row = await get_bot_or_404(session, p.company_id, bot_id)
    cats = list((await session.execute(select(Category).where(Category.company_id == p.company_id, Category.bot_id == row.id)
                                       .order_by(Category.position, Category.id))).scalars())
    items = list((await session.execute(select(Item).where(Item.company_id == p.company_id, Item.bot_id == row.id, Item.is_active.is_(True))
                                        .order_by(Item.id).limit(3))).scalars())
    hours = parse_hours(row.work_hours)
    return await page(request, session, p, "bot_edit.html", "/app/bots", bot=row, cats=cats, items=items,
                      state=manager.state(row.id), has_token=bool(row.token_encrypted),
                      slots=f"{hours.start:02d}:00–{hours.stop:02d}:00", miniapp=miniapp_url(row),
                      public_url=settings.public_url)


@router.post("/{bot_id}/save")
async def bot_save(bot_id: int, request: Request, csrf: str = Form(""), title: str = Form(""),
                   description: str = Form(""), welcome_text: str = Form(""), phone: str = Form(""),
                   address: str = Form(""), work_hours: str = Form(""), owner_chat_id: str = Form(""),
                   token: str = Form(""), p: Principal = Depends(page_principal),
                   session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    back = f"/app/bots/{bot_id}"
    title = title.strip()
    if not 2 <= len(title) <= 120:
        return redirect(back, err="Название бота: от 2 до 120 символов")
    owner_id = None
    if owner_chat_id.strip():
        if not re.fullmatch(r"-?\d{3,15}", owner_chat_id.strip()):
            return redirect(back, err="Telegram id владельца — это число (узнайте у бота командой /myid)")
        owner_id = int(owner_chat_id.strip())
    warn = None
    if token.strip():
        try:
            warn = await _check_token(token.strip())
        except ValueError as e:
            return redirect(back, err=str(e))
        row.token_encrypted = encrypt(token.strip())
    row.title = title
    row.description = description.strip()[:2000]
    row.welcome_text = (welcome_text.strip() or "Добро пожаловать!")[:1000]
    row.phone, row.address, row.work_hours = phone.strip()[:40], address.strip()[:255], work_hours.strip()[:255]
    row.owner_chat_id = owner_id
    await session.commit()
    await manager.sync(row)  # применить новый токен; если бот опубликован — перезапустить
    return redirect(back, msg=warn or "Настройки сохранены")


@router.post("/{bot_id}/publish")
async def bot_publish(bot_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                      session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    if not row.token_encrypted:
        return redirect(f"/app/bots/{bot_id}", err="Сначала вставьте токен бота от @BotFather")
    row.is_published = True
    await session.commit()
    await manager.sync(row)
    await log_event(session, p.company_id, "panel", f"Бот «{row.title}» опубликован")
    return redirect(f"/app/bots/{bot_id}", msg="Бот запущен. Откройте его в Telegram и нажмите /start.")


@router.post("/{bot_id}/stop")
async def bot_stop(bot_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                   session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    row.is_published = False
    await session.commit()
    await manager.stop(row.id)
    return redirect(f"/app/bots/{bot_id}", msg="Бот остановлен")


@router.post("/{bot_id}/test")
async def bot_test(bot_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                   session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    back = f"/app/bots/{bot_id}"
    if not row.owner_chat_id:
        return redirect(back, err="Укажите Telegram id владельца и сохраните настройки")
    if not manager.is_running(row.id):
        return redirect(back, err="Сначала опубликуйте бота")
    ok = await manager.send(row.id, row.owner_chat_id, "✅ Тестовое уведомление BotPilot: заявки будут приходить сюда.")
    if ok:
        return redirect(back, msg="Тестовое уведомление отправлено")
    return redirect(back, err="Не удалось отправить. Откройте бота в Telegram и нажмите /start, затем повторите.")


@router.post("/{bot_id}/delete")
async def bot_delete(bot_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                     session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    await manager.stop(row.id)
    await session.delete(row)
    await session.commit()
    return redirect("/app/bots", msg="Бот удалён")


# ---------- разделы каталога ----------
@router.post("/{bot_id}/categories/add")
async def cat_add(bot_id: int, request: Request, csrf: str = Form(""), title: str = Form(""),
                  p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    row = await get_bot_or_404(session, p.company_id, bot_id)
    title = title.strip()
    if not 1 <= len(title) <= 120:
        return redirect(f"/app/bots/{bot_id}", err="Название раздела: от 1 до 120 символов")
    pos = (await session.execute(select(func.count()).select_from(Category).where(Category.bot_id == row.id,
                                                                                  Category.company_id == p.company_id))).scalar_one()
    session.add(Category(company_id=p.company_id, bot_id=row.id, title=title, position=pos + 1))
    await session.commit()
    return redirect(f"/app/bots/{bot_id}", msg="Раздел добавлен")


@router.post("/categories/{cat_id}/rename")
async def cat_rename(cat_id: int, request: Request, csrf: str = Form(""), title: str = Form(""),
                     p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    cat = (await session.execute(select(Category).where(Category.id == cat_id, Category.company_id == p.company_id))).scalar_one_or_none()
    if not cat:
        raise HTTPException(404, "Раздел не найден")
    title = title.strip()
    if not 1 <= len(title) <= 120:
        return redirect(f"/app/bots/{cat.bot_id}", err="Название раздела: от 1 до 120 символов")
    cat.title = title
    await session.commit()
    return redirect(f"/app/bots/{cat.bot_id}", msg="Раздел переименован")


@router.post("/categories/{cat_id}/delete")
async def cat_delete(cat_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                     session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    cat = (await session.execute(select(Category).where(Category.id == cat_id, Category.company_id == p.company_id))).scalar_one_or_none()
    if not cat:
        raise HTTPException(404, "Раздел не найден")
    bot_id = cat.bot_id
    await session.delete(cat)  # позиции в разделе остаются (category_id -> NULL)
    await session.commit()
    return redirect(f"/app/bots/{bot_id}", msg="Раздел удалён")
