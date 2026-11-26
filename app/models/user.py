"""Модель пользователя (администратор или сотрудник кофейни)."""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import UserRole, utcnow

if TYPE_CHECKING:
    from app.models.partner import Partner


class User(Base):
    """Учётная запись для входа в систему."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'partner')", name="role_valid"),
        # У партнёра обязательно должна быть кофейня, у администратора — нет
        CheckConstraint(
            "(role = 'admin' AND partner_id IS NULL) OR "
            "(role = 'partner' AND partner_id IS NOT NULL)",
            name="partner_link",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    partner_id: Mapped[int | None] = mapped_column(
        ForeignKey("partners.id", ondelete="RESTRICT"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    partner: Mapped["Partner | None"] = relationship(back_populates="users")

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    @property
    def is_partner(self) -> bool:
        return self.role == UserRole.PARTNER

    def __repr__(self) -> str:
        return f"<User {self.login!r} ({self.role})>"
