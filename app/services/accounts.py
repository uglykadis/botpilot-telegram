"""Регистрация и проверка пароля — общая логика для формы сайта и REST API."""
from __future__ import annotations

import logging
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Company, User
from app.services.security import hash_password, verify_password

log = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    """Ошибка, текст которой можно показывать пользователю."""


def validate_credentials(email: str, password: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise AccountError("Укажите корректный email")
    if len(password or "") < 8:
        raise AccountError("Пароль должен быть не короче 8 символов")
    if len(password) > 128:
        raise AccountError("Пароль слишком длинный")
    return email


async def create_account(session: AsyncSession, company_name: str, email: str, password: str) -> User:
    company_name = (company_name or "").strip()
    if not 2 <= len(company_name) <= 120:
        raise AccountError("Название компании: от 2 до 120 символов")
    email = validate_credentials(email, password)
    company = Company(name=company_name, plan="start")
    session.add(company)
    await session.flush()
    user = User(company_id=company.id, email=email, password_hash=hash_password(password), role="owner")
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AccountError("Этот email уже зарегистрирован") from None
    log.info("registered company=%s user=%s", company.id, user.id)
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    user = (await session.execute(select(User).where(User.email == (email or "").strip().lower()))).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(password or "", user.password_hash):
        return None
    return user
