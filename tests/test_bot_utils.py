from datetime import date, datetime, timedelta
from decimal import Decimal

from app.bot import utils as u


def test_phone_normalize():
    assert u.normalize_phone("+7 (999) 123-45-67") == "+79991234567"
    assert u.normalize_phone("8 999 123 45 67") == "+79991234567"
    assert u.normalize_phone("9991234567") == "+79991234567"
    assert u.normalize_phone("123") is None
    assert u.normalize_phone(None) is None
    assert u.normalize_phone("abc") is None


def test_price():
    assert u.fmt_price(Decimal("1500")) == "1 500 ₽"
    assert u.fmt_price(Decimal("99.5")) == "99.50 ₽"
    assert u.fmt_price(0) == "цена по запросу"


def test_day_int_roundtrip():
    d = date(2026, 12, 5)
    assert u.int_to_day(u.day_to_int(d)) == d


def test_slots_exclude_busy_and_past():
    day = date(2026, 12, 7)
    now = datetime(2026, 12, 7, 12, 30, tzinfo=u.TZ)
    busy = {datetime(2026, 12, 7, 15, tzinfo=u.TZ)}
    hours = [s.hour for s in u.slot_times(day, now, busy)]
    assert hours == [14, 16, 17, 18, 19]  # 13:00 уже < now+1ч, 15:00 занято


def test_slots_full_future_day():
    now = datetime(2026, 12, 1, 9, tzinfo=u.TZ)
    assert len(u.slot_times(date(2026, 12, 2), now, set())) == len(u.SLOT_HOURS)


def test_to_local_naive_and_aware():
    naive = datetime(2026, 12, 1, 15)
    assert u.to_local(naive).hour == 15
    utc = datetime(2026, 12, 1, 12, tzinfo=u.timezone.utc)
    assert u.to_local(utc).hour == 15
    assert u.to_local(naive) + timedelta(0) == naive.replace(tzinfo=u.TZ)


def test_parse_hours():
    assert list(u.parse_hours("Ежедневно 10:00–20:00")) == list(range(10, 20))
    assert list(u.parse_hours("Пн-Пт 9-18")) == list(range(9, 18))
    assert u.parse_hours("") == u.SLOT_HOURS
    assert u.parse_hours("по договорённости") == u.SLOT_HOURS
    assert u.parse_hours("20:00–10:00") == u.SLOT_HOURS  # некорректный диапазон -> по умолчанию


def test_slots_follow_custom_hours():
    day = date(2026, 12, 7)
    now = datetime(2026, 12, 1, 9, tzinfo=u.TZ)
    assert [s.hour for s in u.slot_times(day, now, set(), range(12, 15))] == [12, 13, 14]


def test_from_utc():
    assert u.from_utc(datetime(2026, 12, 1, 21, 30)).day == 2  # 21:30 UTC = 00:30 МСК следующего дня
