"""Модель пользователя. Пять ролей — см. UserRole в models/base.py."""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import CLIENT_ROLES, MANAGEMENT_ROLES, ROLE_LABELS, STAFF_ROLES, UserRole, utcnow

if TYPE_CHECKING:
    from app.models.network import Branch, Network

_ROLES_SQL = "'director', 'deputy', 'workshop', 'network_manager', 'branch_staff'"


class User(Base):
    """
    Учётная запись. Привязка к клиенту зависит от роли:
      • director / deputy / workshop — ни к чему не привязаны (видят всё);
      • network_manager — к сети (network_id), филиала нет;
      • branch_staff — к филиалу (branch_id) и его сети (network_id).
    Ограничение CHECK не даёт сохранить «неправильную» привязку даже в обход приложения.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"role IN ({_ROLES_SQL})", name="role_valid"),
        CheckConstraint(
            "(role IN ('director', 'deputy', 'workshop') AND network_id IS NULL AND branch_id IS NULL) OR "
            "(role = 'network_manager' AND network_id IS NOT NULL AND branch_id IS NULL) OR "
            "(role = 'branch_staff' AND network_id IS NOT NULL AND branch_id IS NOT NULL)",
            name="scope_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    network_id: Mapped[int | None] = mapped_column(ForeignKey("networks.id", ondelete="RESTRICT"), index=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="RESTRICT"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    network: Mapped["Network | None"] = relationship(back_populates="users")
    branch: Mapped["Branch | None"] = relationship(back_populates="users", foreign_keys=[branch_id])

    # ---------- роли ----------
    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def is_management(self) -> bool:
        """Гендиректор или заместитель."""
        return self.role in MANAGEMENT_ROLES

    @property
    def is_staff(self) -> bool:
        """Цех или руководство."""
        return self.role in STAFF_ROLES

    @property
    def is_client(self) -> bool:
        """Сотрудник кофейни (филиал или сеть)."""
        return self.role in CLIENT_ROLES

    @property
    def is_manager(self) -> bool:
        return self.role == UserRole.NETWORK_MANAGER

    @property
    def is_branch_staff(self) -> bool:
        return self.role == UserRole.BRANCH_STAFF

    def __repr__(self) -> str:
        return f"<User {self.login!r} ({self.role})>"
