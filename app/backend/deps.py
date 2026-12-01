from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_session
from app.models.entities import User
from app.services.security import decode_token

COOKIE_NAME = "bp_token"


@dataclass(frozen=True)
class Principal:
    user_id: int
    company_id: int
    role: str


def _extract_token(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:]
    return request.cookies.get(COOKIE_NAME)


async def current_principal(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Principal:
    token = _extract_token(request)
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется авторизация")
    user = await session.get(User, int(payload["sub"]))
    # роль и компанию берём из БД, а не из токена: отозванный доступ действует сразу
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь недоступен")
    return Principal(user.id, user.company_id, user.role)


def require_roles(*roles: str):
    async def checker(p: Principal = Depends(current_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав")
        return p

    return checker


# ---------------- веб-панель (страницы) ----------------
import hmac  # noqa: E402
from urllib.parse import urlencode  # noqa: E402

from fastapi.responses import RedirectResponse  # noqa: E402

from app.config import settings  # noqa: E402


class LoginRequired(Exception):
    """Страница требует входа — обработчик перенаправляет на /login."""


async def page_principal(request: Request, session: AsyncSession = Depends(get_session)) -> Principal:
    token = request.cookies.get(COOKIE_NAME)
    payload = decode_token(token) if token else None
    if not payload:
        raise LoginRequired()
    user = await session.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise LoginRequired()
    return Principal(user.id, user.company_id, user.role)


def csrf_for(request: Request) -> str:
    token = request.cookies.get(COOKIE_NAME, "")
    return hmac.new(settings.secret_key.encode(), token.encode(), "sha256").hexdigest()


def check_csrf(request: Request, value: str) -> None:
    if not hmac.compare_digest(csrf_for(request), value or ""):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Форма устарела. Обновите страницу и повторите.")


def need_edit(p: Principal) -> None:
    if p.role not in ("owner", "manager"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав (нужна роль владельца или менеджера)")


def need_owner(p: Principal) -> None:
    if p.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Действие доступно только владельцу")


def redirect(url: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    q = {k: v for k, v in (("msg", msg), ("err", err)) if v}
    if q:
        url += ("&" if "?" in url else "?") + urlencode(q)
    return RedirectResponse(url, status_code=303)
