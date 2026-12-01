"""Товары и услуги."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, check_csrf, need_edit, page_principal, redirect
from app.backend.routes.panel_bots import get_bot_or_404
from app.backend.ui import page
from app.database.session import get_session
from app.models.entities import Bot as BotRow
from app.models.entities import Category, Item, MediaFile

router = APIRouter(prefix="/app/items", tags=["panel"])


async def _get_item(session: AsyncSession, company_id: int, item_id: int) -> Item:
    item = (await session.execute(select(Item).where(Item.id == item_id, Item.company_id == company_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(404, "Позиция не найдена")
    return item


@router.get("")
async def items_page(request: Request, bot: int = 0, edit: int = 0, p: Principal = Depends(page_principal),
                     session: AsyncSession = Depends(get_session)):
    bots = list((await session.execute(select(BotRow).where(BotRow.company_id == p.company_id).order_by(BotRow.id))).scalars())
    if not bots:
        return await page(request, session, p, "items.html", "/app/items", bots=[], cur=None, items=[], cats=[], editing=None, media_n={})
    cur = next((b for b in bots if b.id == bot), bots[0])
    items = list((await session.execute(select(Item).where(Item.company_id == p.company_id, Item.bot_id == cur.id)
                                        .order_by(Item.id.desc()))).scalars())
    cats = list((await session.execute(select(Category).where(Category.company_id == p.company_id, Category.bot_id == cur.id)
                                       .order_by(Category.position, Category.id))).scalars())
    cat_names = {c.id: c.title for c in cats}
    media_n: dict[int, int] = {}
    for m in (await session.execute(select(MediaFile.item_id).where(MediaFile.company_id == p.company_id,
                                                                    MediaFile.item_id.is_not(None)))).scalars():
        media_n[m] = media_n.get(m, 0) + 1
    editing = next((i for i in items if i.id == edit), None)
    return await page(request, session, p, "items.html", "/app/items", bots=bots, cur=cur, items=items, cats=cats,
                      cat_names=cat_names, editing=editing, media_n=media_n)


@router.post("/save")
async def item_save(request: Request, csrf: str = Form(""), item_id: int = Form(0), bot_id: int = Form(...),
                    category_id: int = Form(0), kind: str = Form("service"), title: str = Form(""),
                    description: str = Form(""), price: str = Form("0"), duration_min: str = Form(""),
                    is_active: str = Form(""), p: Principal = Depends(page_principal),
                    session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    bot = await get_bot_or_404(session, p.company_id, bot_id)
    back = f"/app/items?bot={bot.id}"
    title = title.strip()
    if not 2 <= len(title) <= 160:
        return redirect(back, err="Название: от 2 до 160 символов")
    if kind not in ("service", "product"):
        return redirect(back, err="Неверный тип позиции")
    try:
        value = Decimal(price.replace(",", ".").replace(" ", "") or "0")
    except InvalidOperation:
        return redirect(back, err="Цена должна быть числом")
    if value < 0 or value > Decimal("10000000"):
        return redirect(back, err="Цена: от 0 до 10 000 000")
    duration = None
    if kind == "service" and duration_min.strip():
        if not duration_min.strip().isdigit() or not 5 <= int(duration_min) <= 1440:
            return redirect(back, err="Длительность: от 5 до 1440 минут")
        duration = int(duration_min)
    cat_id = None
    if category_id:
        cat = (await session.execute(select(Category).where(Category.id == category_id, Category.company_id == p.company_id,
                                                            Category.bot_id == bot.id))).scalar_one_or_none()
        if not cat:
            return redirect(back, err="Раздел не найден")
        cat_id = cat.id
    if item_id:
        item = await _get_item(session, p.company_id, item_id)
        if item.bot_id != bot.id:
            raise HTTPException(404, "Позиция не найдена")
    else:
        item = Item(company_id=p.company_id, bot_id=bot.id)
        session.add(item)
    item.category_id, item.kind, item.title = cat_id, kind, title
    item.description, item.price, item.duration_min = description.strip()[:2000], value, duration
    item.is_active = bool(is_active)
    await session.commit()
    return redirect(back, msg="Позиция сохранена. Фото и видео добавляются в разделе «Медиа».")


@router.post("/{item_id}/toggle")
async def item_toggle(item_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                      session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    item = await _get_item(session, p.company_id, item_id)
    item.is_active = not item.is_active
    await session.commit()
    return redirect(f"/app/items?bot={item.bot_id}", msg="Показ позиции в боте " + ("включён" if item.is_active else "выключен"))


@router.post("/{item_id}/delete")
async def item_delete(item_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                      session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_edit(p)
    item = await _get_item(session, p.company_id, item_id)
    bot_id = item.bot_id
    await session.delete(item)
    await session.commit()
    return redirect(f"/app/items?bot={bot_id}", msg="Позиция удалена")
