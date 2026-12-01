"""Все сущности платформы. Тенант = Company."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TenantMixin, TimestampMixin

ROLES = ("owner", "manager", "staff")


class Company(Base, TimestampMixin):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    plan: Mapped[str] = mapped_column(String(20), default="start")
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(Base, TenantMixin, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="owner")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Bot(Base, TenantMixin, TimestampMixin):
    __tablename__ = "bots"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    welcome_text: Mapped[str] = mapped_column(Text, default="Добро пожаловать!")
    token_encrypted: Mapped[str | None] = mapped_column(String(512))  # токен Telegram хранится зашифрованным
    owner_chat_id: Mapped[int | None] = mapped_column(BigInteger)  # куда слать уведомления
    phone: Mapped[str] = mapped_column(String(40), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    work_hours: Mapped[str] = mapped_column(String(255), default="")
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)


class Category(Base, TenantMixin):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    position: Mapped[int] = mapped_column(Integer, default=0)


class Item(Base, TenantMixin):
    """Товар или услуга (kind: 'product' | 'service')."""
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(10), default="service")
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    duration_min: Mapped[int | None] = mapped_column(Integer)  # для услуг
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    media: Mapped[list["MediaFile"]] = relationship(back_populates="item")


class MediaFile(Base, TenantMixin, TimestampMixin):
    """Метаданные файла; сам файл лежит в MEDIA_DIR/<company_id>/<stored_name>."""
    __tablename__ = "media_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # image | video
    stored_name: Mapped[str] = mapped_column(String(80), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    gallery: Mapped[str | None] = mapped_column(String(80))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id", ondelete="SET NULL"))
    telegram_file_id: Mapped[str | None] = mapped_column(String(255))  # кеш file_id
    item: Mapped[Item | None] = relationship(back_populates="media")


class Client(Base, TenantMixin, TimestampMixin):
    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("company_id", "bot_id", "telegram_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bot_id: Mapped[int] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    telegram_id: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")


class Booking(Base, TenantMixin, TimestampMixin):
    __tablename__ = "bookings"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="new")  # new|confirmed|cancelled|done


class Order(Base, TenantMixin, TimestampMixin):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="new")


class Event(Base, TenantMixin, TimestampMixin):
    """Журнал действий компании («Последние действия», активность бота)."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))  # client|booking|booking_cancel|order|support|panel
    text: Mapped[str] = mapped_column(String(255), default="")
