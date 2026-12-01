"""Чистые функции (без aiogram и БД) — форматирование, телефоны, слоты записи."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html import escape as esc  # noqa: F401  (реэкспорт)

TZ = timezone(timedelta(hours=3))  # Москва; для других часовых поясов — настройка компании (позже)
SLOT_HOURS = range(10, 20)          # слоты 10:00 … 19:00
DAYS_AHEAD = 7
MIN_LEAD = timedelta(hours=1)       # нельзя записаться на ближайший час
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def now_local() -> datetime:
    return datetime.now(TZ)


def to_local(dt: datetime) -> datetime:
    """SQLite отдаёт naive-время (мы храним местное), PostgreSQL — aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def fmt_price(value) -> str:
    v = Decimal(value or 0)
    if v <= 0:
        return "цена по запросу"
    if v == v.to_integral_value():
        s = f"{int(v):,}".replace(",", " ")
    else:
        s = f"{v:,.2f}".replace(",", " ")
    return f"{s} ₽"


def fmt_dt(dt: datetime) -> str:
    d = to_local(dt)
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m} в {d:%H:%M}"


def fmt_day(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"


def normalize_phone(raw: str | None) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "7" + digits
    elif len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    if 11 <= len(digits) <= 15:
        return "+" + digits
    return None


def day_to_int(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


def int_to_day(n: int) -> date:
    return date(n // 10000, n // 100 % 100, n % 100)  # ValueError при мусоре


def parse_hours(text: str | None) -> range:
    """Часы приёма из текста «Ежедневно 10:00–20:00» -> слоты 10..19. Иначе — по умолчанию."""
    m = re.search(r"(\d{1,2})(?::\d{2})?\s*[-–—]\s*(\d{1,2})(?::\d{2})?", text or "")
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if 0 <= a < b <= 24:
            return range(a, b)
    return SLOT_HOURS


def from_utc(dt: datetime) -> datetime:
    """Время created_at (БД хранит UTC; SQLite отдаёт naive) -> местное."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ)


def slot_times(day: date, now: datetime, busy: set[datetime], hours: range = SLOT_HOURS) -> list[datetime]:
    out: list[datetime] = []
    for h in hours:
        s = datetime(day.year, day.month, day.day, h, tzinfo=TZ)
        if s < now + MIN_LEAD or s in busy:
            continue
        out.append(s)
    return out
