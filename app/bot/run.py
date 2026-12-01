"""Отдельный запуск только ботов (без сайта):  python -m app.bot.run
Обычно не нужен: при запуске сайта (start.bat) боты стартуют автоматически."""
from __future__ import annotations

import asyncio
import logging

from app.bot.manager import manager
from app.database.session import init_models


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    await init_models()
    await manager.start()
    try:
        await asyncio.Event().wait()
    finally:
        await manager.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
