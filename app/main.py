from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.backend.deps import LoginRequired
from app.backend.routes import auth, panel_account, panel_bots, panel_catalog, panel_crm, panel_home, panel_media, public, miniapp
from app.backend.ui import templates
from app.config import settings
from app.database.session import init_models

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("botpilot")

FRONTEND = Path(__file__).parent / "frontend"


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.validate()
    await init_models()
    from app.services.bootstrap import sync_from_env

    try:
        await sync_from_env()
    except Exception:  # noqa: BLE001 — сайт должен стартовать даже при ошибке в настройках
        log.exception("Не удалось применить настройки из start.bat")
    # создаёт недостающие таблицы (безопасно при повторном запуске); миграции Alembic — в планах
    if settings.run_bot:
        from app.bot.manager import manager

        try:
            await manager.start()
            log.info("Боты запущены вместе с сайтом")
        except Exception:  # noqa: BLE001 — сайт должен работать, даже если боты не стартовали
            log.exception("Не удалось запустить ботов")
        try:
            yield
        finally:
            await manager.shutdown()
    else:
        yield


app = FastAPI(title="BotPilot", lifespan=lifespan, docs_url=None if settings.env == "prod" else "/docs", redoc_url=None)
app.mount("/static", StaticFiles(directory=str(FRONTEND / "static")), name="static")

for r in (auth.router, public.router, panel_home.router, panel_bots.router, panel_catalog.router,
          panel_media.router, panel_crm.router, panel_account.router, miniapp.router):
    app.include_router(r)


@app.exception_handler(LoginRequired)
async def _login_required(_: Request, __: LoginRequired):
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    if "/api/" in request.url.path + "/" or request.url.path.startswith("/static"):
        return await http_exception_handler(request, exc)
    return templates.TemplateResponse(request, "error.html", {"code": exc.status_code, "detail": exc.detail},
                                      status_code=exc.status_code)


@app.get("/", include_in_schema=False)
async def landing(request: Request):
    from app.services.plans import PLANS

    return templates.TemplateResponse(request, "landing.html", {"plans": PLANS.values()})


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}
