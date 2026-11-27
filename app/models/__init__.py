"""
Пакет ORM-моделей. Импорт всех моделей здесь нужен, чтобы:
1) SQLAlchemy «увидел» все таблицы при создании схемы;
2) Alembic мог автоматически сравнивать модели со схемой БД.
"""
from app.models.base import (
    CLIENT_ROLES,
    MANAGEMENT_ROLES,
    ORDER_STATUS_LABELS,
    RECIPE_UNIT_LABELS,
    ROLE_LABELS,
    STAFF_ROLES,
    UNIT_FACTOR,
    UNIT_LABELS,
    WRITE_OFF_REASON_LABELS,
    IngredientUnit,
    NetworkKind,
    OrderStatus,
    UserRole,
    WriteOffReason,
)
from app.models.catalog import Category, Product
from app.models.network import Branch, Network
from app.models.order import Order, OrderItem, OrderStatusHistory
from app.models.shift import AppSetting, ProductionShift
from app.models.techcard import Ingredient, TechCard, TechCardItem
from app.models.user import User
from app.models.writeoff import WriteOff

__all__ = [
    "AppSetting", "Branch", "CLIENT_ROLES", "Category", "Ingredient", "IngredientUnit", "MANAGEMENT_ROLES",
    "Network", "NetworkKind", "ORDER_STATUS_LABELS", "Order", "OrderItem", "OrderStatus", "OrderStatusHistory",
    "Product", "ProductionShift", "RECIPE_UNIT_LABELS", "ROLE_LABELS", "STAFF_ROLES", "TechCard", "TechCardItem",
    "UNIT_FACTOR", "UNIT_LABELS", "User", "UserRole", "WRITE_OFF_REASON_LABELS", "WriteOff", "WriteOffReason",
]
