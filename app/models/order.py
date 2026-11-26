"""Заказы кофеен, их позиции и журнал смены статусов."""
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import ORDER_STATUS_LABELS, OrderStatus, TimestampMixin, utcnow

if TYPE_CHECKING:
    from app.models.catalog import Product
    from app.models.partner import Partner
    from app.models.user import User

_STATUS_CHECK = "status IN ('accepted', 'in_production', 'ready', 'delivered', 'cancelled')"


class Order(TimestampMixin, Base):
    """Заявка кофейни на дату доставки."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(_STATUS_CHECK, name="status_valid"),
        Index("ix_orders_delivery_date_status", "delivery_date", "status"),
        # Бизнес-правило: у кофейни максимум ОДИН неотменённый заказ на дату.
        # Частичный уникальный индекс поддерживают и SQLite, и PostgreSQL.
        Index(
            "uq_orders_partner_date_active",
            "partner_id",
            "delivery_date",
            unique=True,
            sqlite_where=text("status != 'cancelled'"),
            postgresql_where=text("status != 'cancelled'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)  # BULO-261128-0012
    partner_id: Mapped[int] = mapped_column(
        ForeignKey("partners.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    delivery_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=OrderStatus.ACCEPTED, nullable=False)
    comment: Mapped[str | None] = mapped_column(String(500))
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    cancel_reason: Mapped[str | None] = mapped_column(String(255))

    partner: Mapped["Partner"] = relationship(back_populates="orders")
    created_by: Mapped["User | None"] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.id"
    )
    history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderStatusHistory.changed_at"
    )

    @property
    def status_label(self) -> str:
        return ORDER_STATUS_LABELS.get(self.status, self.status)

    def recalc_totals(self) -> None:
        """Пересчитывает денормализованные итоги заказа по его позициям."""
        self.total_items = sum(i.quantity for i in self.items)
        self.total_amount = sum((i.line_total for i in self.items), Decimal("0"))


class OrderItem(Base):
    """Позиция заказа. Название, цена и себестоимость фиксируются на момент заказа."""

    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "product_id", name="uq_order_items_order_product"),
        CheckConstraint("quantity > 0", name="qty_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    product_name: Mapped[str] = mapped_column(String(120), nullable=False)   # снимок названия
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)  # снимок цены
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))  # снимок себестоимости
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship()


class OrderStatusHistory(Base):
    """Журнал аудита: кто и когда менял статус заказа."""

    __tablename__ = "order_status_history"
    __table_args__ = (
        CheckConstraint(
            "to_status IN ('accepted', 'in_production', 'ready', 'delivered', 'cancelled')",
            name="to_status_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(16))  # None — заказ только создан
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    note: Mapped[str | None] = mapped_column(String(255))

    order: Mapped[Order] = relationship(back_populates="history")
    changed_by: Mapped["User | None"] = relationship()
