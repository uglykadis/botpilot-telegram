"""Публичные страницы: вход, регистрация, выход."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.deps import COOKIE_NAME
from app.backend.ui import templates
from app.config import settings
from app.database.session import get_session
from app.services import ratelimit
from app.services.accounts import AccountError, authenticate, create_account
from app.services.security import create_token

log = logging.getLogger(__name__)
router = APIRouter()


def _login_redirect(user) -> RedirectResponse:
    resp = RedirectResponse("/app", status_code=303)
    resp.set_cookie(COOKIE_NAME, create_token(user.id, user.company_id, user.role), httponly=True,
                    samesite="lax", secure=settings.env == "prod", max_age=settings.token_ttl_minutes * 60)
    return resp


def _auth_page(request: Request, mode: str, err: str | None = None, email: str = "", company: str = "", code: int = 200):
    return templates.TemplateResponse(request, "auth.html", {"mode": mode, "err": err, "email": email,
                                                             "company_name": company}, status_code=code)


@router.get("/login")
async def login_page(request: Request):
    return _auth_page(request, "login")


@router.post("/login")
async def login(request: Request, email: str = Form(""), password: str = Form(""),
                session: AsyncSession = Depends(get_session)):
    key = f"login:{request.client.host if request.client else '?'}:{email.strip().lower()}"
    if not ratelimit.allow(key):
        return _auth_page(request, "login", "Слишком много попыток. Подождите 5 минут.", email, code=429)
    user = await authenticate(session, email, password)
    if not user:
        return _auth_page(request, "login", "Неверный email или пароль", email, code=401)
    ratelimit.reset(key)
    return _login_redirect(user)


@router.get("/register")
async def register_page(request: Request):
    return _auth_page(request, "register")


@router.post("/register")
async def register(request: Request, company_name: str = Form(""), email: str = Form(""),
                   password: str = Form(""), session: AsyncSession = Depends(get_session)):
    ip = request.client.host if request.client else "?"
    if not ratelimit.allow(f"register:{ip}", limit=10, window=3600):
        return _auth_page(request, "register", "Слишком много регистраций с вашего адреса. Попробуйте позже.",
                          email, company_name, 429)
    try:
        user = await create_account(session, company_name, email, password)
    except AccountError as e:
        return _auth_page(request, "register", str(e), email, company_name, 400)
    return _login_redirect(user)


@router.get("/logout")
async def logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp
