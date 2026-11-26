"""Каталог: категории и продукция BULO."""
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

if TYPE_CHECKING:
    from app.models.techcard import TechCard


class Category(Base):
    """Категория выпечки: Синнабоны, Круассаны, Слойки, Тарты, Сезонное."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    accent_color: Mapped[str] = mapped_column(String(7), default="#F26A1B")  # цвет заглушки фото

    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Product(TimestampMixin, Base):
    """Позиция выпечки в оптовом каталоге."""

    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("weight_g > 0", name="weight_positive"),
        CheckConstraint("order_step > 0", name="step_positive"),
        CheckConstraint("min_qty > 0", name="min_qty_positive"),
        CheckConstraint("wholesale_price >= 0", name="price_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)              # описание / состав
    weight_g: Mapped[int] = mapped_column(Integer, nullable=False)
    order_step: Mapped[int] = mapped_column(Integer, default=1)       # кратность заказа
    min_qty: Mapped[int] = mapped_column(Integer, default=1)          # минимальная партия
    wholesale_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    image_path: Mapped[str | None] = mapped_column(String(255))       # None → SVG-заглушка
    is_available: Mapped[bool] = mapped_column(Boolean, default=True) # False — «стоп-лист»
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False) # мягкое удаление
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    category: Mapped[Category] = relationship(back_populates="products")
    tech_card: Mapped["TechCard | None"] = relationship(
        back_populates="product", uselist=False, cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Product {self.id} {self.name!r}>"
