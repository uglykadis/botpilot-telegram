from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import COOKIE_NAME, Principal, current_principal
from app.config import settings
from app.database.session import get_session
from app.models.entities import Company, User
from app.services.security import create_token, hash_password, verify_password

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, samesite="lax",
        secure=settings.env == "prod", max_age=settings.token_ttl_minutes * 60,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(data: RegisterIn, response: Response, session: AsyncSession = Depends(get_session)):
    company = Company(name=data.company_name.strip(), plan="start")
    session.add(company)
    await session.flush()
    user = User(company_id=company.id, email=data.email.lower(),
                password_hash=hash_password(data.password), role="owner")
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Этот email уже зарегистрирован") from None
    token = create_token(user.id, company.id, user.role)
    _set_cookie(response, token)
    log.info("registered company=%s user=%s", company.id, user.id)
    return {"company_id": company.id, "token": token}


@router.post("/login")
async def login(data: LoginIn, response: Response, session: AsyncSession = Depends(get_session)):
    user = (await session.execute(select(User).where(User.email == data.email.lower()))).scalar_one_or_none()
    # одинаковый ответ для «нет пользователя» и «неверный пароль»
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный email или пароль")
    token = create_token(user.id, user.company_id, user.role)
    _set_cookie(response, token)
    return {"token": token}


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.get("/me")
async def me(p: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session)):
    company = await session.get(Company, p.company_id)
    return {"user_id": p.user_id, "role": p.role, "company": {"id": company.id, "name": company.name, "plan": company.plan}}
