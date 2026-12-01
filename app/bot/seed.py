"""DEMO-каталог: услуги и товары барбершопа. Всё созданное помечено DEMO."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Category, Item


async def fill_demo(session: AsyncSession, company_id: int, bot_id: int) -> None:
    hair = Category(company_id=company_id, bot_id=bot_id, title="✂️ Стрижки", position=1)
    shop = Category(company_id=company_id, bot_id=bot_id, title="🧴 Уход", position=2)
    session.add_all([hair, shop])
    await session.flush()
    rows = [
        (hair, "service", "Мужская стрижка (DEMO)", "Классическая или модельная стрижка.", 1500, 60),
        (hair, "service", "Борода (DEMO)", "Моделирование и уход за бородой.", 900, 30),
        (hair, "service", "Стрижка + борода (DEMO)", "Комплекс со скидкой.", 2200, 90),
        (shop, "product", "Масло для бороды (DEMO)", "Натуральное масло, 30 мл.", 750, None),
        (shop, "product", "Воск для укладки (DEMO)", "Сильная фиксация, 80 г.", 650, None),
    ]
    for cat, kind, title, desc, price, dur in rows:
        session.add(Item(company_id=company_id, bot_id=bot_id, category_id=cat.id, kind=kind, title=title,
                         description=desc, price=price, duration_min=dur))
