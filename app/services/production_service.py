"""
Производственный план цеха на дату доставки.

  • Сводка по позициям — сколько штук каждого изделия испечь за ночь;
  • Матрица по кофейням — строки: выпечка, столбцы: кофейни (в порядке маршрута),
    на пересечении — количество для фасовки по коробкам;
  • Массовая смена статусов заказов и закрытие смены.

В план попадают все НЕОТМЕНЁННЫЕ заказы на выбранную дату доставки.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core import deadline
from app.core.formatting import date_human
from app.models import (
    ORDER_STATUS_LABELS, Order, OrderItem, OrderStatus, OrderStatusHistory, Product, ProductionShift, User,
)
from app.models.base import utcnow
from app.services.errors import ServiceError

# Рабочая цепочка статусов (без «Отменён»): двигаться можно только вперёд
FLOW = [OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, OrderStatus.READY, OrderStatus.DELIVERED]


def _orders_for(db: Session, day: date) -> list[Order]:
    return db.scalars(
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.product).selectinload(Product.category),
                 selectinload(Order.partner))
        .where(Order.delivery_date == day, Order.status != OrderStatus.CANCELLED)
    ).all()


def plan(db: Session, day: date) -> dict:
    """Полный производственный план на дату (сводка, матрица, заказы, статусы, смена)."""
    orders = sorted(_orders_for(db, day), key=lambda o: (o.partner.route_order, o.partner.name))
    cancelled = db.scalars(select(Order.number).where(Order.delivery_date == day,
                                                      Order.status == OrderStatus.CANCELLED)).all()

    # ---------- Сводка по позициям ----------
    by_product: dict[int, dict] = {}
    matrix: dict[int, dict[int, int]] = defaultdict(dict)  # product_id → {partner_id: qty}
    for o in orders:
        for it in o.items:
            p = it.product
            row = by_product.setdefault(p.id, {
                "product_id": p.id, "name": it.product_name, "category": p.category.name,
                "category_sort": p.category.sort_order, "sort": p.sort_order,
                "color": p.category.accent_color, "category_slug": p.category.slug,
                "weight_g": p.weight_g, "qty": 0, "orders": 0, "amount": Decimal("0"),
            })
            row["qty"] += it.quantity
            row["orders"] += 1
            row["amount"] += it.line_total
            matrix[p.id][o.partner_id] = matrix[p.id].get(o.partner_id, 0) + it.quantity

    summary = sorted(by_product.values(), key=lambda r: (r["category_sort"], r["sort"], r["name"]))
    for r in summary:
        r["weight_kg"] = round(r["qty"] * r["weight_g"] / 1000, 2)
        r["amount"] = float(r["amount"])

    # ---------- Матрица ----------
    partners = []
    seen = set()
    for o in orders:
        if o.partner_id not in seen:
            seen.add(o.partner_id)
            partners.append({"id": o.partner_id, "name": o.partner.name, "route_order": o.partner.route_order,
                             "order_id": o.id, "status": o.status})
    rows = []
    for r in summary:
        cells = [matrix[r["product_id"]].get(p["id"], 0) for p in partners]
        rows.append({"product_id": r["product_id"], "name": r["name"], "cells": cells, "total": sum(cells)})
    col_totals = [sum(row["cells"][i] for row in rows) for i in range(len(partners))]

    # ---------- Статусы и смена ----------
    status_counts = {s.value: 0 for s in FLOW}
    for o in orders:
        status_counts[o.status] += 1
    shift = db.scalar(select(ProductionShift).where(ProductionShift.production_date == day))
    dl = deadline.deadline_for(day)

    return {
        "date": day.isoformat(),
        "date_human": date_human(day),
        "deadline": dl.isoformat(),
        "intake_open": deadline.now_local() < dl,   # пока приём открыт, план ещё может измениться
        "totals": {
            "orders": len(orders), "partners": len(partners),
            "pieces": sum(r["qty"] for r in summary),
            "amount": float(sum((o.total_amount for o in orders), Decimal("0"))),
            "weight_kg": round(sum(r["weight_kg"] for r in summary), 2),
        },
        "summary": summary,
        "matrix": {"partners": partners, "rows": rows, "col_totals": col_totals,
                   "grand_total": sum(col_totals)},
        "orders": [
            {"id": o.id, "number": o.number, "partner": o.partner.name, "address": o.partner.address,
             "delivery_notes": o.partner.delivery_notes or "", "phone": o.partner.phone,
             "route_order": o.partner.route_order, "status": o.status,
             "status_label": ORDER_STATUS_LABELS[o.status], "comment": o.comment or "",
             "total_items": o.total_items, "total_amount": float(o.total_amount)}
            for o in orders
        ],
        "cancelled": cancelled,
        "status_counts": status_counts,
        "shift": {"closed": bool(shift and shift.is_closed),
                  "closed_at": shift.closed_at.isoformat() if shift and shift.closed_at else None},
    }


# ----------------------------- Статусы -----------------------------

def _move(order: Order, to: str, user: User, note: str | None = None) -> None:
    order.history.append(OrderStatusHistory(from_status=order.status, to_status=to,
                                            changed_by_id=user.id, note=note))
    order.status = to
    order.updated_at = utcnow()


def bulk_status(db: Session, day: date, to_status: str, user: User,
                order_ids: list[int] | None = None) -> dict:
    """
    Массово переводит заказы на дату в статус `to_status`.
    Двигаются только заказы, стоящие в цепочке РАНЬШЕ целевого статуса
    (например, «Все в цех» не откатит уже готовые заказы обратно).
    """
    if to_status not in FLOW or to_status == OrderStatus.ACCEPTED:
        raise ServiceError("Массово можно перевести только в «В цехе», «Готов к отгрузке» или «Доставлен»")
    _ensure_shift_open(db, day)
    target = FLOW.index(to_status)
    q = (select(Order).options(selectinload(Order.history))
         .where(Order.delivery_date == day, Order.status != OrderStatus.CANCELLED))
    if order_ids:
        q = q.where(Order.id.in_(order_ids))
    moved, skipped = [], 0
    for o in db.scalars(q):
        if FLOW.index(o.status) < target:
            _move(o, to_status, user, "Массовая смена статуса")
            moved.append(o.number)
        else:
            skipped += 1
    db.commit()
    return {"moved": len(moved), "skipped": skipped, "numbers": moved,
            "status_label": ORDER_STATUS_LABELS[to_status]}


def set_order_status(db: Session, order_id: int, to_status: str, user: User, note: str | None = None) -> Order:
    """Смена статуса одного заказа администратором: вперёд по цепочке или отмена."""
    order = db.scalar(select(Order).options(selectinload(Order.history)).where(Order.id == order_id))
    if order is None:
        raise ServiceError("Заказ не найден", 404)
    _ensure_shift_open(db, order.delivery_date)
    if order.status == OrderStatus.CANCELLED:
        raise ServiceError("Заказ отменён — изменить статус нельзя", 409)
    if to_status == OrderStatus.CANCELLED:
        if order.status == OrderStatus.DELIVERED:
            raise ServiceError("Доставленный заказ отменить нельзя", 409)
        order.cancel_reason = (note or "").strip() or "Отменён цехом"
        _move(order, to_status, user, order.cancel_reason)
    elif to_status in FLOW:
        if FLOW.index(to_status) <= FLOW.index(order.status):
            raise ServiceError("Статус можно менять только вперёд: Принят → В цехе → Готов → Доставлен", 409)
        _move(order, to_status, user, note)
    else:
        raise ServiceError("Неизвестный статус")
    db.commit()
    return order


# ----------------------------- Смена -----------------------------

def _ensure_shift_open(db: Session, day: date) -> None:
    shift = db.scalar(select(ProductionShift).where(ProductionShift.production_date == day))
    if shift and shift.is_closed:
        raise ServiceError(f"Смена на {date_human(day)} закрыта. Откройте её, чтобы менять статусы", 409)


def set_shift(db: Session, day: date, closed: bool, user: User) -> dict:
    """
    Закрытие смены: все неотменённые заказы на дату должны быть «Готов» или «Доставлен».
    Закрытая смена блокирует изменения статусов (защита от случайных правок задним числом).
    """
    shift = db.scalar(select(ProductionShift).where(ProductionShift.production_date == day))
    if shift is None:
        shift = ProductionShift(production_date=day)
        db.add(shift)
    if closed:
        pending = db.scalars(select(Order.number).where(
            Order.delivery_date == day,
            Order.status.in_([OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION]))).all()
        if pending:
            raise ServiceError(f"Нельзя закрыть смену: заказы ещё в работе ({', '.join(pending)})", 409)
        shift.is_closed, shift.closed_at, shift.closed_by_id = True, utcnow(), user.id
    else:
        shift.is_closed, shift.closed_at, shift.closed_by_id = False, None, None
    db.commit()
    return {"closed": shift.is_closed}
