"""
Списания выпечки в филиалах.

  • Кофейня отправляет списания за смену (сегодня или за последние дни — чтобы можно было
    дослать забытое): позиция, количество, причина, комментарий.
  • Исправить ошибку можно удалением строки в течение того же дня (по Бишкеку).
  • Цех и руководство видят все списания с фильтрами по датам, сети и филиалу,
    итоги по позициям, филиалам и причинам. Сумма — по оптовой цене на момент списания.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import now_local
from app.core.formatting import date_human, local_date
from app.models import WRITE_OFF_REASON_LABELS, Branch, Network, Product, User, WriteOff
from app.schemas.org import WriteOffCreate
from app.services.errors import ServiceError

# За сколько прошлых дней можно дослать списание
BACKDATE_DAYS = 3


def _check_date(d: date) -> None:
    today = now_local().date()
    if d > today:
        raise ServiceError("Списание нельзя оформить на будущую дату")
    if d < today - timedelta(days=BACKDATE_DAYS):
        raise ServiceError(f"Списание можно дослать не позднее чем за {BACKDATE_DAYS} дня")


def create(db: Session, user: User, branch: Branch, data: WriteOffCreate) -> list[WriteOff]:
    """Сохраняет строки списания за смену (филиал уже проверен на доступ)."""
    _check_date(data.write_off_date)
    ids = {i.product_id for i in data.items}
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}
    rows = []
    for it in data.items:
        p = products.get(it.product_id)
        if p is None or p.is_archived:
            raise ServiceError("Позиция не найдена в каталоге")
        price = Decimal(p.wholesale_price)
        rows.append(WriteOff(
            branch_id=branch.id, write_off_date=data.write_off_date, product_id=p.id, product_name=p.name,
            quantity=it.quantity, reason=it.reason, comment=it.comment, unit_price=price,
            amount=price * it.quantity, created_by_id=user.id,
        ))
    db.add_all(rows)
    db.commit()
    return rows


def delete(db: Session, user: User, w: WriteOff) -> None:
    """Удалить ошибочную строку можно только в день её создания (по Бишкеку)."""
    if local_date(w.created_at) != now_local().date():
        raise ServiceError("Удалить списание можно только в день, когда оно отправлено", 409)
    db.delete(w)
    db.commit()


def to_dict(w: WriteOff, with_branch: bool = False) -> dict:
    d = {
        "id": w.id, "date": w.write_off_date.isoformat(), "date_human": date_human(w.write_off_date),
        "product_id": w.product_id, "product": w.product_name, "quantity": w.quantity,
        "reason": w.reason, "reason_label": w.reason_label, "comment": w.comment or "",
        "unit_price": float(w.unit_price), "amount": float(w.amount),
        "author": w.created_by.full_name if w.created_by else "—",
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "deletable": local_date(w.created_at) == now_local().date(),
    }
    if with_branch:
        d.update(branch_id=w.branch_id, branch=w.branch.display_name, network=w.branch.network.name,
                 network_id=w.branch.network_id)
    return d


def list_for_branches(db: Session, branch_ids: list[int], date_from: date, date_to: date) -> list[WriteOff]:
    return list(db.scalars(
        select(WriteOff).options(selectinload(WriteOff.created_by),
                                 selectinload(WriteOff.branch).selectinload(Branch.network))
        .where(WriteOff.branch_id.in_(branch_ids), WriteOff.write_off_date.between(date_from, date_to))
        .order_by(WriteOff.write_off_date.desc(), WriteOff.created_at.desc())
    ))


def report(db: Session, date_from: date, date_to: date, network_id: int | None = None,
           branch_id: int | None = None) -> dict:
    """Списания по точкам для цеха и руководства: строки + итоги по позициям, филиалам, причинам."""
    if date_from > date_to:
        raise ServiceError("Дата «с» позже даты «по»", 422)
    q = (select(WriteOff).join(Branch).join(Network)
         .options(selectinload(WriteOff.created_by), selectinload(WriteOff.branch).selectinload(Branch.network))
         .where(WriteOff.write_off_date.between(date_from, date_to)))
    if network_id:
        q = q.where(Branch.network_id == network_id)
    if branch_id:
        q = q.where(WriteOff.branch_id == branch_id)
    rows = list(db.scalars(q.order_by(WriteOff.write_off_date.desc(), Network.name, Branch.name)))

    by_product: dict[str, dict] = defaultdict(lambda: {"quantity": 0, "amount": Decimal("0")})
    by_branch: dict[int, dict] = {}
    by_reason: dict[str, dict] = defaultdict(lambda: {"quantity": 0, "amount": Decimal("0")})
    for w in rows:
        by_product[w.product_name]["quantity"] += w.quantity
        by_product[w.product_name]["amount"] += w.amount
        b = by_branch.setdefault(w.branch_id, {"branch": w.branch.display_name, "network": w.branch.network.name,
                                               "quantity": 0, "amount": Decimal("0"), "lines": 0})
        b["quantity"] += w.quantity
        b["amount"] += w.amount
        b["lines"] += 1
        by_reason[w.reason]["quantity"] += w.quantity
        by_reason[w.reason]["amount"] += w.amount

    def money(d: dict) -> dict:
        return {**d, "amount": float(d["amount"])}

    return {
        "date_from": date_from.isoformat(), "date_to": date_to.isoformat(),
        "period_human": date_human(date_from) if date_from == date_to else f"{date_human(date_from)} — {date_human(date_to)}",
        "rows": [to_dict(w, with_branch=True) for w in rows],
        "by_product": sorted(({"product": k, **money(v)} for k, v in by_product.items()), key=lambda r: -r["quantity"]),
        "by_branch": sorted((money(v) for v in by_branch.values()), key=lambda r: -r["amount"]),
        "by_reason": sorted(({"reason": k, "label": WRITE_OFF_REASON_LABELS[k], **money(v)} for k, v in by_reason.items()),
                            key=lambda r: -r["quantity"]),
        "totals": {"quantity": sum(w.quantity for w in rows), "amount": float(sum((w.amount for w in rows), Decimal("0"))),
                   "lines": len(rows), "branches": len(by_branch)},
    }
