"""Конфигурация из переменных окружения (без внешних зависимостей)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv(path: Path) -> None:
    """Минимальный загрузчик .env (без внешних зависимостей). Пустые значения пропускаются."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


_load_dotenv(Path.cwd() / ".env")


def _env(name: str, default: str | None = None, required: bool = False) -> str:
    value = os.environ.get(name) or default
    if required and not value:
        raise RuntimeError(f"Переменная окружения {name} обязательна")
    return value or ""


DEV_KEY = "dev-only-change-me-dev-only-change-me-0"


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: _env("BOTPILOT_ENV", "dev"))
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", "sqlite+aiosqlite:///./botpilot.db")
    )
    secret_key: str = field(default_factory=lambda: _env("SECRET_KEY", DEV_KEY))
    token_ttl_minutes: int = field(default_factory=lambda: int(_env("TOKEN_TTL_MINUTES", "720")))
    media_dir: Path = field(default_factory=lambda: Path(_env("MEDIA_DIR", str(BASE_DIR / "media"))))
    max_image_mb: int = field(default_factory=lambda: int(_env("MAX_IMAGE_MB", "8")))
    max_video_mb: int = field(default_factory=lambda: int(_env("MAX_VIDEO_MB", "50")))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", ""))
    bot_token: str = field(default_factory=lambda: _env("BOT_TOKEN", ""))
    owner_chat_id: int | None = field(default_factory=lambda: int(_env("OWNER_CHAT_ID", "0")) or None)
    run_bot: bool = field(default_factory=lambda: _env("RUN_BOT", "1") != "0")
    demo_plans: bool = field(default_factory=lambda: _env("DEMO_PLANS", "1") != "0")
    public_url: str = field(default_factory=lambda: _env("PUBLIC_URL", "").rstrip("/"))
    proxy_url: str = field(default_factory=lambda: _env("PROXY_URL", ""))
    admin_email: str = field(default_factory=lambda: _env("ADMIN_EMAIL", ""))
    admin_password: str = field(default_factory=lambda: _env("ADMIN_PASSWORD", ""))
    company_name: str = field(default_factory=lambda: _env("COMPANY_NAME", "Моя компания"))
    bot_id: int | None = field(default_factory=lambda: int(_env("BOT_ID", "0")) or None)

    def validate(self) -> None:
        """В production небезопасный ключ недопустим."""
        if self.env == "prod" and (self.secret_key == DEV_KEY or len(self.secret_key) < 32):
            raise RuntimeError("SECRET_KEY должен быть задан в production (минимум 32 символа)")


settings = Settings()
