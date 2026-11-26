"""Модель кофейни-партнёра."""
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin

if TYPE_CHECKING:
    from app.models.order import Order
    from app.models.user import User


class Partner(TimestampMixin, Base):
    """Кофейня, которая заказывает выпечку у цеха BULO."""

    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(200))      # юрлицо / ИП для накладной
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    delivery_notes: Mapped[str | None] = mapped_column(String(255))  # «вход со двора»
    contact_person: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str | None] = mapped_column(String(120))
    route_order: Mapped[int] = mapped_column(Integer, default=0)      # порядок объезда курьером
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)    # False — заблокирован

    users: Mapped[list["User"]] = relationship(back_populates="partner")
    orders: Mapped[list["Order"]] = relationship(back_populates="partner")

    def __repr__(self) -> str:
        return f"<Partner {self.id} {self.name!r}>"
