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
    """
    Роли пользователей. Публичной регистрации нет: аккаунты создают
    director/deputy, а network_manager — только бариста своей сети.
    """

    DIRECTOR = "director"                # генеральный директор: полный доступ
    DEPUTY = "deputy"                    # заместитель: полный доступ, кроме аккаунтов директора
    WORKSHOP = "workshop"                # сотрудник цеха: план, фасовка, сырьё, статусы
    NETWORK_MANAGER = "network_manager"  # владелец/управляющий сети: все филиалы своей сети
    BRANCH_STAFF = "branch_staff"        # бариста конкретного филиала


ROLE_LABELS: dict[str, str] = {
    UserRole.DIRECTOR: "Генеральный директор",
    UserRole.DEPUTY: "Заместитель директора",
    UserRole.WORKSHOP: "Сотрудник цеха",
    UserRole.NETWORK_MANAGER: "Управляющий сети",
    UserRole.BRANCH_STAFF: "Сотрудник филиала",
}

# Группы ролей для проверки прав
MANAGEMENT_ROLES = frozenset({UserRole.DIRECTOR, UserRole.DEPUTY})                  # руководство
STAFF_ROLES = frozenset({UserRole.DIRECTOR, UserRole.DEPUTY, UserRole.WORKSHOP})    # цех + руководство
CLIENT_ROLES = frozenset({UserRole.NETWORK_MANAGER, UserRole.BRANCH_STAFF})         # кофейни


class OrderStatus(StrEnum):
    """Жизненный цикл заказа."""

    ACCEPTED = "accepted"            # Принят
    IN_PRODUCTION = "in_production"  # Готовится (в цехе)
    READY = "ready"                  # Готов
    DELIVERED = "delivered"          # Доставлен
    CANCELLED = "cancelled"          # Отменён


# Человекочитаемые подписи статусов (для интерфейса и документов)
ORDER_STATUS_LABELS: dict[str, str] = {
    OrderStatus.ACCEPTED: "Принят",
    OrderStatus.IN_PRODUCTION: "Готовится",
    OrderStatus.READY: "Готов",
    OrderStatus.DELIVERED: "Доставлен",
    OrderStatus.CANCELLED: "Отменён",
}


class NetworkKind(StrEnum):
    """Тип клиента: сеть кофеен или группа одиночных кофеен."""

    CHAIN = "chain"              # сеть (Zebra Coffee, Неро, Зерно…)
    INDEPENDENT = "independent"  # «Одиночные кофейни» — у каждой точки свой владелец


class WriteOffReason(StrEnum):
    """Причины списания выпечки в кофейне."""

    UNSOLD = "unsold"        # не продано за смену
    EXPIRED = "expired"      # истёк срок годности
    DAMAGED = "damaged"      # повреждено при доставке
    DEFECT = "defect"        # производственный брак
    OTHER = "other"          # другое


WRITE_OFF_REASON_LABELS: dict[str, str] = {
    WriteOffReason.UNSOLD: "Не продано за смену",
    WriteOffReason.EXPIRED: "Истёк срок годности",
    WriteOffReason.DAMAGED: "Повреждено при доставке",
    WriteOffReason.DEFECT: "Брак производства",
    WriteOffReason.OTHER: "Другое",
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
