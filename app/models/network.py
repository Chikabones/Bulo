"""Клиенты цеха: сети кофеен (Network) и их филиалы (Branch)."""
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import NetworkKind, TimestampMixin

if TYPE_CHECKING:
    from app.models.order import Order
    from app.models.user import User
    from app.models.writeoff import WriteOff


class Network(TimestampMixin, Base):
    """
    Сеть кофеен/ресторанов (Zebra Coffee, Неро, Зерно…) или группа
    «Одиночные кофейни» (kind = independent), куда входят самостоятельные точки.
    """

    __tablename__ = "networks"
    __table_args__ = (CheckConstraint("kind IN ('chain', 'independent')", name="kind_valid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default=NetworkKind.CHAIN, nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # False — вся сеть заблокирована

    branches: Mapped[list["Branch"]] = relationship(back_populates="network", order_by="Branch.route_order")
    users: Mapped[list["User"]] = relationship(back_populates="network")

    @property
    def is_chain(self) -> bool:
        return self.kind == NetworkKind.CHAIN

    def __repr__(self) -> str:
        return f"<Network {self.id} {self.name!r}>"


class Branch(TimestampMixin, Base):
    """Филиал (точка доставки). Заказы и списания всегда привязаны к филиалу."""

    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("network_id", "name", name="uq_branches_network_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    network_id: Mapped[int] = mapped_column(
        ForeignKey("networks.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)       # «Чуй, 147» / «Кофейня «Тоо»»
    legal_name: Mapped[str | None] = mapped_column(String(200))          # юрлицо / ИП для накладной
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    delivery_notes: Mapped[str | None] = mapped_column(String(255))      # «вход со двора»
    contact_person: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str | None] = mapped_column(String(120))
    route_order: Mapped[int] = mapped_column(Integer, default=0)          # порядок объезда курьером
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)       # False — точка отключена

    network: Mapped[Network] = relationship(back_populates="branches")
    users: Mapped[list["User"]] = relationship(back_populates="branch", foreign_keys="User.branch_id")
    orders: Mapped[list["Order"]] = relationship(back_populates="branch")
    write_offs: Mapped[list["WriteOff"]] = relationship(back_populates="branch")

    @property
    def display_name(self) -> str:
        """Полное название для цеха и документов: «Zebra Coffee · Чуй» или «Кофейня «Тоо»»."""
        if self.network is not None and self.network.is_chain:
            return f"{self.network.name} · {self.name}"
        return self.name

    @property
    def is_operational(self) -> bool:
        """Точка может работать: активна и она, и её сеть."""
        return self.is_active and (self.network is None or self.network.is_active)

    def __repr__(self) -> str:
        return f"<Branch {self.id} {self.name!r}>"
