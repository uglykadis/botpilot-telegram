"""Главная и аналитика."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import Principal, page_principal
from app.backend.ui import page
from app.database.session import get_session
from app.services import analytics

router = APIRouter(prefix="/app", tags=["panel"])


@router.get("")
async def home(request: Request, p: Principal = Depends(page_principal), session: AsyncSession = Depends(get_session)):
    week = await analytics.build(session, p.company_id, 7)
    month = await analytics.build(session, p.company_id, 30)
    events = await analytics.recent_events(session, p.company_id, 10)
    return await page(request, session, p, "home.html", "/app", week=week, month=month, events=events)


@router.get("/analytics")
async def analytics_page(request: Request, period: int = 7, p: Principal = Depends(page_principal),
                         session: AsyncSession = Depends(get_session)):
    period = 30 if period == 30 else 7
    data = await analytics.build(session, p.company_id, period)
    return await page(request, session, p, "analytics.html", "/app/analytics", data=data, period=period)
