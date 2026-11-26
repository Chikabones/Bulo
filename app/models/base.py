"""Общие элементы моделей: миксин временных меток и перечисления."""
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import DateTime
from sqlalchemy.orm import Mapped, mapped_column


def utcnow() -> datetime:
    """Текущее время в UTC (в БД всегда храним UTC, показываем — по Бишкеку)."""
    return datetime.now(timezone.utc)


class TimestampMixin:
    """Добавляет в таблицу поля created_at / updated_at."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class UserRole(StrEnum):
    """Роли пользователей системы."""

    ADMIN = "admin"      # администратор / владелец цеха BULO
    PARTNER = "partner"  # сотрудник кофейни-партнёра


class OrderStatus(StrEnum):
    """Жизненный цикл заказа."""

    ACCEPTED = "accepted"            # Принят
    IN_PRODUCTION = "in_production"  # В цехе
    READY = "ready"                  # Готов к отгрузке
    DELIVERED = "delivered"          # Доставлен
    CANCELLED = "cancelled"          # Отменён


# Человекочитаемые подписи статусов (для интерфейса и документов)
ORDER_STATUS_LABELS: dict[str, str] = {
    OrderStatus.ACCEPTED: "Принят",
    OrderStatus.IN_PRODUCTION: "В цехе",
    OrderStatus.READY: "Готов к отгрузке",
    OrderStatus.DELIVERED: "Доставлен",
    OrderStatus.CANCELLED: "Отменён",
}


class IngredientUnit(StrEnum):
    """Единица закупки сырья. В рецептах используется «мелкая» единица."""

    KG = "kg"    # закупаем в кг, в ТТК — граммы
    L = "l"      # закупаем в литрах, в ТТК — миллилитры
    PCS = "pcs"  # штуки (яйца) — и там, и там штуки


UNIT_LABELS: dict[str, str] = {"kg": "кг", "l": "л", "pcs": "шт"}
RECIPE_UNIT_LABELS: dict[str, str] = {"kg": "г", "l": "мл", "pcs": "шт"}
# Сколько «мелких» единиц в одной закупочной (г в кг, мл в л)
UNIT_FACTOR: dict[str, int] = {"kg": 1000, "l": 1000, "pcs": 1}
