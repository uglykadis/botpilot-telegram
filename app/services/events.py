from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Event


async def log_event(session: AsyncSession, company_id: int, kind: str, text: str) -> None:
    session.add(Event(company_id=company_id, kind=kind, text=text[:255]))
    await session.commit()
