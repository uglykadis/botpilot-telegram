"""Синхронизация данных из start.bat / .env с базой при каждом запуске:
кабинет (email + пароль), бот (токен, Telegram id владельца). Менять настройки можно прямо в start.bat."""
from __future__ import annotations

import logging

from sqlalchemy import select

from app.config import settings
from app.database.session import SessionLocal
from app.models.entities import Bot, Company, User
from app.services.accounts import AccountError, create_account, validate_credentials
from app.services.crypto import decrypt, encrypt
from app.services.security import hash_password, verify_password

log = logging.getLogger("botpilot.bootstrap")


async def sync_from_env() -> None:
    if not (settings.admin_email and settings.admin_password):
        if settings.bot_token:
            log.warning("BOT_TOKEN задан, но не заданы ADMIN_EMAIL и ADMIN_PASSWORD — бот не создан")
        return
    try:
        email = validate_credentials(settings.admin_email, settings.admin_password)
    except AccountError as e:
        log.error("ADMIN_EMAIL/ADMIN_PASSWORD в start.bat: %s", e)
        return
    async with SessionLocal() as s:
        user = (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = await create_account(s, settings.company_name, email, settings.admin_password)
            log.info("Кабинет создан: %s", email)
        elif not verify_password(settings.admin_password, user.password_hash):
            user.password_hash = hash_password(settings.admin_password)
            await s.commit()
            log.info("Пароль кабинета %s обновлён из start.bat", email)
        company = await s.get(Company, user.company_id)
        if settings.company_name and company.name != settings.company_name:
            company.name = settings.company_name
            await s.commit()

        token = settings.bot_token
        if not token:
            return
        row = (await s.execute(select(Bot).where(Bot.company_id == user.company_id).order_by(Bot.id))).scalars().first()
        if row is None:
            row = Bot(company_id=user.company_id, title=settings.company_name or "Мой бот")
            s.add(row)
        if decrypt(row.token_encrypted) != token:
            row.token_encrypted = encrypt(token)
        if settings.owner_chat_id:
            row.owner_chat_id = settings.owner_chat_id
        row.is_published = True
        await s.commit()
        log.info("Бот синхронизирован с start.bat (id владельца: %s)", settings.owner_chat_id or "не задан")
