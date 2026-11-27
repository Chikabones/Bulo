"""Списания выпечки в филиалах (непроданное, просрочка, брак…)."""
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import WRITE_OFF_REASON_LABELS, utcnow

if TYPE_CHECKING:
    from app.models.catalog import Product
    from app.models.network import Branch
    from app.models.user import User


class WriteOff(Base):
    """
    Строка списания за смену: филиал, дата, изделие, количество и причина.
    Цена фиксируется на момент списания — так сумма потерь не «плывёт» при смене прайса.
    """

    __tablename__ = "write_offs"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="qty_positive"),
        CheckConstraint("reason IN ('unsold', 'expired', 'damaged', 'defect', 'other')", name="reason_valid"),
        Index("ix_write_offs_date_branch", "write_off_date", "branch_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="RESTRICT"), index=True, nullable=False)
    write_off_date: Mapped[date] = mapped_column(Date, nullable=False)   # дата смены
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    product_name: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(String(300))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)   # оптовая цена на момент списания
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)       # quantity × unit_price
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    branch: Mapped["Branch"] = relationship(back_populates="write_offs")
    product: Mapped["Product"] = relationship()
    created_by: Mapped["User | None"] = relationship()

    @property
    def reason_label(self) -> str:
        return WRITE_OFF_REASON_LABELS.get(self.reason, self.reason)
