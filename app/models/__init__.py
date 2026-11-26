"""
Пакет ORM-моделей. Импорт всех моделей здесь нужен, чтобы:
1) SQLAlchemy «увидел» все таблицы при создании схемы;
2) Alembic мог автоматически генерировать миграции.
"""
from app.models.base import (
    ORDER_STATUS_LABELS,
    RECIPE_UNIT_LABELS,
    UNIT_FACTOR,
    UNIT_LABELS,
    IngredientUnit,
    OrderStatus,
    UserRole,
)
from app.models.catalog import Category, Product
from app.models.order import Order, OrderItem, OrderStatusHistory
from app.models.partner import Partner
from app.models.shift import AppSetting, ProductionShift
from app.models.techcard import Ingredient, TechCard, TechCardItem
from app.models.user import User

__all__ = [
    "AppSetting", "Category", "Ingredient", "IngredientUnit", "Order", "OrderItem",
    "OrderStatus", "OrderStatusHistory", "ORDER_STATUS_LABELS", "Partner", "Product",
    "ProductionShift", "RECIPE_UNIT_LABELS", "TechCard", "TechCardItem", "UNIT_FACTOR",
    "UNIT_LABELS", "User", "UserRole",
]
