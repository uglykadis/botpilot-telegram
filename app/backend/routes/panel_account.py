"""Настройки компании, сотрудники, подписка (тарифы и лимиты)."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, check_csrf, need_owner, page_principal, redirect
from app.backend.ui import page
from app.config import settings
from app.database.session import get_session
from app.models.entities import Bot as BotRow
from app.models.entities import Company, MediaFile, User
from app.services.accounts import AccountError, validate_credentials
from app.services.events import log_event
from app.services.plans import PLANS, PlanLimitError, ensure_count_limit, get_plan
from app.services.security import hash_password, verify_password

log = logging.getLogger(__name__)
router = APIRouter(prefix="/app", tags=["panel"])


async def _staff(session, company_id):
    q = select(User).where(User.company_id == company_id, User.is_active.is_(True)).order_by(User.id)
    return list((await session.execute(q)).scalars())


@router.get("/settings")
async def settings_page(request: Request, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    staff = await _staff(session, p.company_id)
    me = await session.get(User, p.user_id)
    return await page(request, session, p, "settings.html", "/app/settings", staff=staff, me=me)


@router.post("/settings/company")
async def company_save(request: Request, csrf: str = Form(""), name: str = Form(""), p: Principal = Depends(page_principal),
                       session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_owner(p)
    name = name.strip()
    if not 2 <= len(name) <= 120:
        return redirect("/app/settings", err="Название компании: от 2 до 120 символов")
    (await session.get(Company, p.company_id)).name = name
    await session.commit()
    return redirect("/app/settings", msg="Название сохранено")


@router.post("/settings/password")
async def password_change(request: Request, csrf: str = Form(""), old_password: str = Form(""), new_password: str = Form(""),
                          p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    user = await session.get(User, p.user_id)
    if not verify_password(old_password, user.password_hash):
        return redirect("/app/settings", err="Текущий пароль неверен")
    if not 8 <= len(new_password) <= 128:
        return redirect("/app/settings", err="Новый пароль: от 8 до 128 символов")
    user.password_hash = hash_password(new_password)
    await session.commit()
    return redirect("/app/settings", msg="Пароль изменён")


@router.post("/settings/staff/add")
async def staff_add(request: Request, csrf: str = Form(""), email: str = Form(""), password: str = Form(""),
                    role: str = Form("staff"), p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_owner(p)
    company = await session.get(Company, p.company_id)
    count = len(await _staff(session, p.company_id))
    try:
        ensure_count_limit(company.plan, "staff", count)
    except PlanLimitError as e:
        return redirect("/app/settings", err=f"{e}. Расширить команду можно на тарифе BUSINESS или PRO.")
    if role not in ("manager", "staff"):
        return redirect("/app/settings", err="Неверная роль")
    try:
        email = validate_credentials(email, password)
    except AccountError as e:
        return redirect("/app/settings", err=str(e))
    session.add(User(company_id=p.company_id, email=email, password_hash=hash_password(password), role=role))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return redirect("/app/settings", err="Этот email уже используется")
    await log_event(session, p.company_id, "panel", f"Добавлен сотрудник {email}")
    return redirect("/app/settings", msg="Сотрудник добавлен")


@router.post("/settings/staff/{user_id}/remove")
async def staff_remove(user_id: int, request: Request, csrf: str = Form(""), p: Principal = Depends(page_principal),
                       session: AsyncSession = Depends(get_session)):
    check_csrf(request, csrf)
    need_owner(p)
    user = (await session.execute(select(User).where(User.id == user_id, User.company_id == p.company_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(404, "Сотрудник не найден")
    if user.id == p.user_id or user.role == "owner":
        return redirect("/app/settings", err="Владельца удалить нельзя")
    user.is_active = False  # доступ закрывается сразу: роль и активность проверяются по БД при каждом запросе
    await session.commit()
    return redirect("/app/settings", msg="Доступ сотрудника закрыт")


# ---------- подписка ----------
@router.get("/subscription")
async def subscription_page(request: Request, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    company = await session.get(Company, p.company_id)
    bots = (await session.execute(select(func.count()).select_from(BotRow).where(BotRow.company_id == p.company_id))).scalar_one()
    used = (await session.execute(select(func.coalesce(func.sum(MediaFile.size), 0)).where(MediaFile.company_id == p.company_id))).scalar_one()
    staff = len(await _staff(session, p.company_id))
    return await page(request, session, p, "subscription.html", "/app/subscription", usage={"bots": bots, "staff": staff, "used": int(used)},
                      current=get_plan(company.plan), demo_plans=settings.demo_plans)


@router.post("/subscription/change")
async def plan_change(request: Request, csrf: str = Form(""), plan_code: str = Form(""), p: Principal = Depends(page_principal),
                      session: AsyncSession = Depends(get_session)):
    """DEMO-переключение тарифа без оплаты. Реальная оплата — только через официального платёжного провайдера."""
    check_csrf(request, csrf)
    need_owner(p)
    if not settings.demo_plans:
        return redirect("/app/subscription", err="Онлайн-оплата пока не подключена")
    if plan_code not in PLANS:
        raise HTTPException(400, "Неизвестный тариф")
    new = PLANS[plan_code]
    bots = (await session.execute(select(func.count()).select_from(BotRow).where(BotRow.company_id == p.company_id))).scalar_one()
    staff = len(await _staff(session, p.company_id))
    used = (await session.execute(select(func.coalesce(func.sum(MediaFile.size), 0)).where(MediaFile.company_id == p.company_id))).scalar_one()
    if bots > new.max_bots:
        return redirect("/app/subscription", err=f"Нельзя перейти на {new.title}: ботов {bots}, лимит {new.max_bots}. Удалите лишних.")
    if staff > new.max_staff:
        return redirect("/app/subscription", err=f"Нельзя перейти на {new.title}: сотрудников {staff}, лимит {new.max_staff}.")
    if used > new.max_media_mb * 1024 * 1024:
        return redirect("/app/subscription", err=f"Нельзя перейти на {new.title}: медиа занимают больше {new.max_media_mb} МБ.")
    (await session.get(Company, p.company_id)).plan = plan_code
    await session.commit()
    await log_event(session, p.company_id, "panel", f"Тариф изменён на {new.title} (DEMO)")
    return redirect("/app/subscription", msg=f"Тариф {new.title} включён (DEMO, без оплаты)")
