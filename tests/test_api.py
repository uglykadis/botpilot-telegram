"""Интеграционные тесты API. Требуют fastapi, sqlalchemy, aiosqlite, httpx (см. requirements.txt).
НЕ были запущены при подготовке: в среде разработки эти пакеты отсутствовали."""
import os

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("sqlalchemy")
pytest.importorskip("aiosqlite")
httpx = pytest.importorskip("httpx")

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["RUN_BOT"] = "0"

from app.database.session import init_models  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
async def client():
    from app.database.session import engine

    await init_models()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c
    await engine.dispose()


REG = {"company_name": "Борода", "email": "a@example.com", "password": "password123"}


@pytest.mark.anyio
async def test_register_login_me(client):
    r = await client.post("/api/auth/register", json=REG)
    assert r.status_code == 201
    assert (await client.post("/api/auth/register", json=REG)).status_code == 409
    r = await client.post("/api/auth/login", json={"email": REG["email"], "password": REG["password"]})
    assert r.status_code == 200
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"})
    assert me.json()["company"]["plan"] == "start"


@pytest.mark.anyio
async def test_unauthorized(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.post("/api/auth/login", json={"email": "x@example.com", "password": "whatever1"})
    assert r.status_code == 401


async def _register_form(client, company, email):
    r = await client.post("/register", data={"company_name": company, "email": email, "password": "password123"})
    assert r.status_code == 303 and r.headers["location"] == "/app"
    return r.cookies.get("bp_token")


def _csrf(client):
    import hashlib, hmac
    from app.config import settings
    token = client.cookies.get("bp_token", "")
    return hmac.new(settings.secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()


@pytest.mark.anyio
async def test_panel_requires_login(client):
    r = await client.get("/app")
    assert r.status_code == 303 and r.headers["location"] == "/login"


@pytest.mark.anyio
async def test_panel_pages_and_csrf(client):
    await _register_form(client, "Салон А", "a@example.com")
    for path in ("/app", "/app/bots", "/app/clients", "/app/bookings", "/app/items", "/app/media",
                 "/app/analytics", "/app/settings", "/app/subscription"):
        assert (await client.get(path)).status_code == 200, path
    # без CSRF-токена изменение запрещено
    r = await client.post("/app/bots/create", data={"title": "Бот", "csrf": "bad"})
    assert r.status_code == 403
    r = await client.post("/app/bots/create", data={"title": "Бот А", "csrf": _csrf(client), "demo": "1"})
    assert r.status_code == 303 and "/app/bots/" in r.headers["location"]
    # лимит START: второй бот создать нельзя
    r = await client.post("/app/bots/create", data={"title": "Бот Б", "csrf": _csrf(client)})
    assert "err=" in r.headers["location"]


@pytest.mark.anyio
async def test_tenant_isolation(client):
    await _register_form(client, "Салон А", "a2@example.com")
    r = await client.post("/app/bots/create", data={"title": "Бот А", "csrf": _csrf(client)})
    bot_url = r.headers["location"].split("?")[0]
    assert (await client.get(bot_url)).status_code == 200
    client.cookies.clear()
    await _register_form(client, "Салон Б", "b2@example.com")
    assert (await client.get(bot_url)).status_code == 404  # чужой бот недоступен
