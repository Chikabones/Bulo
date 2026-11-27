"""
Производственный план цеха на дату доставки.

  • Сводка по позициям — сколько штук каждого изделия испечь за ночь;
  • Разбивка по сетям — итог каждой сети и её филиалов;
  • Матрица фасовки — строки: выпечка, столбцы: филиалы (сгруппированы по сетям,
    внутри — по маршруту), на пересечении — количество в коробку;
  • Статус точек — кто отправил заказ, кто ещё нет, у кого дедлайн прошёл без заказа;
  • Смена статусов (массово и по одному) и закрытие смены.

В план попадают все НЕОТМЕНЁННЫЕ заказы на дату, в том числе от новых филиалов,
которые добавили управляющие сетей.

Права на статусы: цех переводит «Принят → Готовится → Готов»; доставку и отмену
отмечает руководство.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core import deadline
from app.core.formatting import date_human
from app.models import (
    MANAGEMENT_ROLES, ORDER_STATUS_LABELS, Branch, Network, Order, OrderItem, OrderStatus, OrderStatusHistory,
    Product, ProductionShift, User,
)
from app.models.base import utcnow
from app.services.errors import ServiceError

# Рабочая цепочка статусов (без «Отменён»): двигаться можно только вперёд
FLOW = [OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, OrderStatus.READY, OrderStatus.DELIVERED]
# Какие статусы может ставить цех (остальное — руководство)
WORKSHOP_TARGETS = {OrderStatus.IN_PRODUCTION, OrderStatus.READY}


def _branch_key(b: Branch) -> tuple:
    """Порядок филиалов: сначала сети по имени, затем одиночные кофейни; внутри — маршрут."""
    return (not b.network.is_chain, b.network.name, b.route_order, b.name)


def _orders_for(db: Session, day: date) -> list[Order]:
    return db.scalars(
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.product).selectinload(Product.category),
                 selectinload(Order.branch).selectinload(Branch.network))
        .where(Order.delivery_date == day, Order.status != OrderStatus.CANCELLED)
    ).all()


def branch_status(db: Session, day: date) -> dict:
    """
    Статус каждой активной точки на дату:
      sent    — заказ отправлен (показываем номер, статус, штуки);
      waiting — заказа нет, но приём ещё открыт;
      overdue — заказа нет, а дедлайн 22:00 уже прошёл.
    """
    dl = deadline.deadline_for(day)
    closed = deadline.now_local() >= dl
    branches = db.scalars(
        select(Branch).join(Network).options(selectinload(Branch.network))
        .where(Branch.is_active.is_(True), Network.is_active.is_(True))
    ).all()
    orders = {o.branch_id: o for o in db.scalars(select(Order).where(
        Order.delivery_date == day, Order.status != OrderStatus.CANCELLED))}
    rows = []
    for b in sorted(branches, key=_branch_key):
        o = orders.get(b.id)
        state = "sent" if o else ("overdue" if closed else "waiting")
        rows.append({
            "branch_id": b.id, "branch": b.name, "display_name": b.display_name, "network": b.network.name,
            "network_id": b.network_id, "is_chain": b.network.is_chain, "address": b.address, "phone": b.phone,
            "state": state,
            "order": None if o is None else {"id": o.id, "number": o.number, "status": o.status,
                                             "status_label": ORDER_STATUS_LABELS[o.status],
                                             "total_items": o.total_items,
                                             "updated_at": o.updated_at.isoformat() if o.updated_at else None},
        })
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in ("sent", "waiting", "overdue")}
    return {"rows": rows, "counts": counts, "total": len(rows), "deadline": dl.isoformat(), "intake_closed": closed}


def plan(db: Session, day: date) -> dict:
    """Полный производственный план на дату."""
    orders = sorted(_orders_for(db, day), key=lambda o: _branch_key(o.branch))
    cancelled = db.scalars(select(Order.number).where(Order.delivery_date == day,
                                                      Order.status == OrderStatus.CANCELLED)).all()

    # ---------- Сводка по позициям и матрица ----------
    by_product: dict[int, dict] = {}
    matrix: dict[int, dict[int, int]] = defaultdict(dict)  # product_id → {branch_id: qty}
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
            matrix[p.id][o.branch_id] = matrix[p.id].get(o.branch_id, 0) + it.quantity

    summary = sorted(by_product.values(), key=lambda r: (r["category_sort"], r["sort"], r["name"]))
    for r in summary:
        r["weight_kg"] = round(r["qty"] * r["weight_g"] / 1000, 2)
        r["amount"] = float(r["amount"])

    # Столбцы матрицы — филиалы с заказами, сгруппированные по сетям
    columns = [{"id": o.branch_id, "name": o.branch.name, "display_name": o.branch.display_name,
                "network": o.branch.network.name, "network_id": o.branch.network_id,
                "is_chain": o.branch.network.is_chain, "route_order": o.branch.route_order,
                "order_id": o.id, "status": o.status} for o in orders]
    groups = []
    for c in columns:
        if groups and groups[-1]["network_id"] == c["network_id"]:
            groups[-1]["span"] += 1
        else:
            groups.append({"network_id": c["network_id"], "network": c["network"], "span": 1})
    rows = []
    for r in summary:
        cells = [matrix[r["product_id"]].get(c["id"], 0) for c in columns]
        rows.append({"product_id": r["product_id"], "name": r["name"], "cells": cells, "total": sum(cells)})
    col_totals = [sum(row["cells"][i] for row in rows) for i in range(len(columns))]

    # ---------- Разбивка по сетям ----------
    networks: dict[int, dict] = {}
    for o, total in zip(orders, col_totals):
        n = networks.setdefault(o.branch.network_id, {"network_id": o.branch.network_id,
                                                      "network": o.branch.network.name,
                                                      "is_chain": o.branch.network.is_chain,
                                                      "pieces": 0, "orders": 0, "branches": [],
                                                      "products": defaultdict(int)})
        n["pieces"] += total
        n["orders"] += 1
        n["branches"].append({"name": o.branch.name, "pieces": total, "status": o.status,
                              "status_label": ORDER_STATUS_LABELS[o.status]})
        for it in o.items:
            n["products"][it.product_name] += it.quantity
    by_network = []
    for n in networks.values():
        n["products"] = [{"name": k, "qty": v} for k, v in sorted(n["products"].items(), key=lambda kv: -kv[1])]
        by_network.append(n)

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
            "orders": len(orders), "partners": len(columns), "branches": len(columns),
            "networks": len(by_network),
            "pieces": sum(r["qty"] for r in summary),
            "amount": float(sum((o.total_amount for o in orders), Decimal("0"))),
            "weight_kg": round(sum(r["weight_kg"] for r in summary), 2),
        },
        "summary": summary,
        "by_network": by_network,
        "matrix": {"partners": columns, "columns": columns, "groups": groups, "rows": rows,
                   "col_totals": col_totals, "grand_total": sum(col_totals)},
        "orders": [
            {"id": o.id, "number": o.number, "partner": o.branch.display_name, "branch": o.branch.name,
             "network": o.branch.network.name, "address": o.branch.address,
             "delivery_notes": o.branch.delivery_notes or "", "phone": o.branch.phone,
             "route_order": o.branch.route_order, "status": o.status,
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

def _check_target(user: User, to_status: str) -> None:
    if user.role in MANAGEMENT_ROLES:
        return
    if to_status not in WORKSHOP_TARGETS:
        raise ServiceError("Цех может ставить статусы «Готовится» и «Готов». "
                           "Доставку и отмену отмечает руководство", 403)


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
    (например, «Все — готовится» не откатит уже готовые заказы обратно).
    """
    if to_status not in FLOW or to_status == OrderStatus.ACCEPTED:
        raise ServiceError("Массово можно перевести только в «Готовится», «Готов» или «Доставлен»")
    _check_target(user, to_status)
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
    """Смена статуса одного заказа: вперёд по цепочке или отмена (только руководство)."""
    order = db.scalar(select(Order).options(selectinload(Order.history)).where(Order.id == order_id))
    if order is None:
        raise ServiceError("Заказ не найден", 404)
    if to_status not in FLOW and to_status != OrderStatus.CANCELLED:
        raise ServiceError("Неизвестный статус")
    _check_target(user, to_status)
    _ensure_shift_open(db, order.delivery_date)
    if order.status == OrderStatus.CANCELLED:
        raise ServiceError("Заказ отменён — изменить статус нельзя", 409)
    if to_status == OrderStatus.CANCELLED:
        if order.status == OrderStatus.DELIVERED:
            raise ServiceError("Доставленный заказ отменить нельзя", 409)
        order.cancel_reason = (note or "").strip() or "Отменён цехом"
        _move(order, to_status, user, order.cancel_reason)
    else:
        if FLOW.index(to_status) <= FLOW.index(order.status):
            raise ServiceError("Статус можно менять только вперёд: Принят → Готовится → Готов → Доставлен", 409)
        _move(order, to_status, user, note)
    db.commit()
    return order


# ----------------------------- Смена -----------------------------

def _ensure_shift_open(db: Session, day: date) -> None:
    shift = db.scalar(select(ProductionShift).where(ProductionShift.production_date == day))
    if shift and shift.is_closed:
        raise ServiceError(f"Смена на {date_human(day)} закрыта. Откройте её, чтобы менять статусы", 409)


def set_shift(db: Session, day: date, closed: bool, user: User) -> dict:
    """
    Закрытие смены (руководство): все неотменённые заказы на дату должны быть «Готов» или «Доставлен».
    Закрытая смена блокирует изменения статусов (защита от случайных правок задним числом).
    """
    if user.role not in MANAGEMENT_ROLES:
        raise ServiceError("Закрыть или открыть смену может только руководство", 403)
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
