"""
«Заказ на завтра» — единая сводка по точкам для руководства и цеха.

Поток: кофейня (бариста / управляющий сети) отправляет заказ на дату D = завтра
(по Бишкеку) до (D − 1) 22:00 → заказ сразу виден здесь:

  • director / deputy — все сети и филиалы, статусы, суммы, лента событий;
  • workshop          — те же точки и количества для планирования выпечки и закупки,
                        но БЕЗ денежных сумм; статусы «Готовится» и «Готов».

Кофейня видит только свои точки (`branch_overview`): бариста — свой филиал,
управляющий — филиалы своей сети. Чужие точки в ответ не попадают.

Дублей нет по построению: у филиала максимум один неотменённый заказ на дату
(уникальный индекс), правка меняет этот же заказ, а в ленте повторные правки
одного заказа схлопываются в одно событие «изменён N раз».
"""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core import deadline
from app.core.formatting import date_human
from app.models import (
    MANAGEMENT_ROLES, ORDER_STATUS_LABELS, Branch, Order, OrderStatus, OrderStatusHistory, User,
)
from app.services import production_service, scope

FEED_LIMIT = 40


def tomorrow() -> date:
    """Завтра по часовому поясу цеха (Asia/Bishkek), а не сервера."""
    return deadline.now_local().date() + timedelta(days=1)


def _event_kind(h: OrderStatusHistory) -> str:
    if h.from_status is None:
        return "created"
    if h.from_status == h.to_status:
        return "updated"
    if h.to_status == OrderStatus.CANCELLED:
        return "cancelled"
    return "status"


_KIND_TEXT = {"created": "Заказ отправлен", "updated": "Заказ изменён", "cancelled": "Заказ отменён"}


def events(db: Session, day: date, limit: int = FEED_LIMIT) -> list[dict]:
    """
    Лента событий по заказам на дату: отправка, правки, смена статусов, отмена.
    Повторные правки одного заказа схлопываются в одно событие (последнее по времени).
    """
    rows = db.scalars(
        select(OrderStatusHistory)
        .join(Order)
        .options(selectinload(OrderStatusHistory.order).selectinload(Order.branch).selectinload(Branch.network),
                 selectinload(OrderStatusHistory.changed_by))
        .where(Order.delivery_date == day)
        .order_by(OrderStatusHistory.changed_at.desc(), OrderStatusHistory.id.desc())
    ).all()
    feed: list[dict] = []
    updates: dict[int, dict] = {}
    for h in rows:
        kind = _event_kind(h)
        if kind == "updated" and h.order_id in updates:
            updates[h.order_id]["times"] += 1      # уже есть более позднее событие правки
            continue
        o = h.order
        ev = {
            "kind": kind,
            "order_id": o.id, "number": o.number,
            "branch_id": o.branch_id, "branch": o.branch.display_name, "network": o.branch.network.name,
            "status": h.to_status, "status_label": ORDER_STATUS_LABELS.get(h.to_status, h.to_status),
            "text": _KIND_TEXT.get(kind) or f"Статус: {ORDER_STATUS_LABELS.get(h.to_status, h.to_status)}",
            "note": h.note if kind != "updated" else None,
            "by": h.changed_by.full_name if h.changed_by else None,
            "at": h.changed_at.isoformat() if h.changed_at else None,
            "times": 1,
        }
        if kind == "updated":
            updates[h.order_id] = ev
        feed.append(ev)
    return feed[:limit]


def _items_of(o: Order) -> list[dict]:
    return [{"product_id": i.product_id, "name": i.product_name, "quantity": i.quantity} for i in o.items]


def overview(db: Session, user: User, day: date | None = None) -> dict:
    """
    Сводка «заказ на завтра» для цеха и руководства.
    Денежные суммы получают только director / deputy.
    """
    day = day or tomorrow()
    see_money = user.role in MANAGEMENT_ROLES
    status = production_service.branch_status(db, day)
    orders = {o.id: o for o in db.scalars(
        select(Order).options(selectinload(Order.items))
        .where(Order.delivery_date == day, Order.status != OrderStatus.CANCELLED))}

    networks: dict[int, dict] = {}
    products: dict[int, dict] = {}
    status_counts = {s.value: 0 for s in production_service.FLOW}
    pieces = 0
    amount = 0.0
    for r in status["rows"]:
        n = networks.setdefault(r["network_id"], {
            "network_id": r["network_id"], "network": r["network"], "is_chain": r["is_chain"],
            "branches": [], "sent": 0, "total": 0, "pieces": 0, **({"amount": 0.0} if see_money else {}),
        })
        row = {"branch_id": r["branch_id"], "branch": r["branch"], "display_name": r["display_name"],
               "address": r["address"], "phone": r["phone"], "state": r["state"], "order": None}
        n["total"] += 1
        if r["order"]:
            o = orders[r["order"]["id"]]
            info = {**r["order"], "comment": o.comment or "", "items": _items_of(o),
                    "editable_by_branch": o.status == OrderStatus.ACCEPTED and not status["intake_closed"]}
            if see_money:
                info["total_amount"] = float(o.total_amount)
                n["amount"] += float(o.total_amount)
                amount += float(o.total_amount)
            row["order"] = info
            n["sent"] += 1
            n["pieces"] += o.total_items
            pieces += o.total_items
            status_counts[o.status] += 1
            for it in o.items:
                p = products.setdefault(it.product_id, {"product_id": it.product_id, "name": it.product_name,
                                                        "qty": 0, "branches": 0})
                p["qty"] += it.quantity
                p["branches"] += 1
        n["branches"].append(row)

    dl = deadline.deadline_for(day)
    summary = {
        "branches_total": status["total"], **status["counts"],
        "orders": status["counts"]["sent"], "pieces": pieces,
        "networks": len(networks), "status_counts": status_counts,
    }
    if see_money:
        summary["amount"] = amount
    return {
        "date": day.isoformat(),
        "date_human": date_human(day),
        "is_tomorrow": day == tomorrow(),
        "deadline": dl.isoformat(),
        "intake_open": not status["intake_closed"],
        "seconds_left": deadline.seconds_left(day),
        "summary": summary,
        "networks": list(networks.values()),
        "products": sorted(products.values(), key=lambda p: -p["qty"]),
        "events": events(db, day),
        "can": {
            "see_money": see_money,
            "statuses": ([OrderStatus.IN_PRODUCTION, OrderStatus.READY]
                         + ([OrderStatus.DELIVERED] if see_money else [])),
            "close_shift": see_money,
        },
    }


def branch_overview(db: Session, user: User, day: date | None = None) -> dict:
    """
    «Заказ на завтра» глазами кофейни: только свои точки (бариста — одна, управляющий — вся сеть).
    Без сумм по сети и без чужих филиалов.
    """
    day = day or tomorrow()
    branches = scope.visible_branches(db, user, only_active=True)
    ids = [b.id for b in branches]
    orders = defaultdict(lambda: None, {o.branch_id: o for o in db.scalars(
        select(Order).where(Order.delivery_date == day, Order.branch_id.in_(ids),
                            Order.status != OrderStatus.CANCELLED))})
    closed = not deadline.is_order_open(day)
    rows = []
    for b in branches:
        o = orders[b.id]
        rows.append({
            "branch_id": b.id, "branch": b.name, "display_name": b.display_name,
            "state": "sent" if o else ("overdue" if closed else "waiting"),
            "order": None if o is None else {
                "id": o.id, "number": o.number, "status": o.status, "status_label": o.status_label,
                "total_items": o.total_items,
                "editable": o.status == OrderStatus.ACCEPTED and not closed,
            },
        })
    return {
        "date": day.isoformat(), "date_human": date_human(day),
        "deadline": deadline.deadline_for(day).isoformat(),
        "intake_open": not closed, "seconds_left": deadline.seconds_left(day),
        "branches": rows,
        "sent": sum(1 for r in rows if r["state"] == "sent"), "total": len(rows),
    }
