"""Сырьё и технико-технологические карты (ТТК)."""
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import utcnow

if TYPE_CHECKING:
    from app.models.catalog import Product


class Ingredient(Base):
    """Позиция справочника сырья (мука, масло, сахар...)."""

    __tablename__ = "ingredients"
    __table_args__ = (
        CheckConstraint("unit IN ('kg', 'l', 'pcs')", name="unit_valid"),
        CheckConstraint("price_per_unit >= 0", name="price_non_negative"),
        CheckConstraint("stock_qty >= 0", name="stock_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    unit: Mapped[str] = mapped_column(String(8), nullable=False)                  # kg / l / pcs
    price_per_unit: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # сом за кг/л/шт
    stock_qty: Mapped[Decimal] = mapped_column(Numeric(12, 3), default=Decimal("0"))  # остаток в unit
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:
        return f"<Ingredient {self.name!r} {self.unit}>"


class TechCard(Base):
    """Шапка ТТК: к какому изделию относится рецепт и на какой выход рассчитан."""

    __tablename__ = "tech_cards"
    __table_args__ = (
        CheckConstraint("output_qty > 0", name="output_positive"),
        CheckConstraint("waste_percent >= 0 AND waste_percent <= 100", name="waste_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    output_qty: Mapped[int] = mapped_column(Integer, default=1)                 # рецепт на N изделий
    waste_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"))  # тех. потери
    process_notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    product: Mapped["Product"] = relationship(back_populates="tech_card")
    items: Mapped[list["TechCardItem"]] = relationship(
        back_populates="tech_card", cascade="all, delete-orphan", order_by="TechCardItem.id"
    )


class TechCardItem(Base):
    """Строка рецепта: ингредиент и его количество (г / мл / шт) на весь выход ТТК."""

    __tablename__ = "tech_card_items"
    __table_args__ = (
        UniqueConstraint("tech_card_id", "ingredient_id", name="uq_tech_card_items_card_ingredient"),
        CheckConstraint("quantity > 0", name="qty_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tech_card_id: Mapped[int] = mapped_column(
        ForeignKey("tech_cards.id", ondelete="CASCADE"), index=True, nullable=False
    )
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)

    tech_card: Mapped[TechCard] = relationship(back_populates="items")
    ingredient: Mapped[Ingredient] = relationship()
