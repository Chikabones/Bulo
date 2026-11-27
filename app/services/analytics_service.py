"""
Аналитика для дашборда администратора:
  • KPI-карточки на ближайшую дату доставки (завтра);
  • сравнение с тем же днём неделей раньше;
  • динамика заказов по дням (7 дней + завтрашний план) — для графика;
  • топ-5 самых заказываемых позиций за 7 дней;
  • выручка, валовая прибыль и отмены за 7 дней.

Отменённые заказы в выручку и штуки не входят.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, OrderStatus, ProductionShift

_WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
_MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


@dataclass
class DayKpi:
    delivery_date: date
    total_amount: Decimal   # сумма заказов, сом
    total_items: int        # единиц выпечки
    branches_count: int     # филиалов-заказчиков
    orders_count: int
    shift_closed: bool      # закрыта ли производственная смена


def day_kpi(db: Session, delivery_date: date) -> DayKpi:
    """Сводные показатели по всем неотменённым заказам на дату."""
    row = db.execute(
        select(
            func.coalesce(func.sum(Order.total_amount), 0),
            func.coalesce(func.sum(Order.total_items), 0),
            func.count(func.distinct(Order.branch_id)),
            func.count(Order.id),
        ).where(Order.delivery_date == delivery_date, Order.status != OrderStatus.CANCELLED)
    ).one()
    shift = db.scalar(select(ProductionShift).where(ProductionShift.production_date == delivery_date))
    return DayKpi(
        delivery_date=delivery_date,
        total_amount=Decimal(str(row[0])),
        total_items=int(row[1]),
        branches_count=int(row[2]),
        orders_count=int(row[3]),
        shift_closed=bool(shift and shift.is_closed),
    )


def delta_percent(current: Decimal | int, previous: Decimal | int) -> float | None:
    """Изменение в процентах относительно прошлого значения (None — сравнивать не с чем)."""
    if not previous:
        return None
    return round(float((Decimal(current) - Decimal(previous)) / Decimal(previous) * 100), 1)


def daily_series(db: Session, start: date, end: date) -> list[dict]:
    """Сумма, штуки и число заказов по каждой дате доставки в диапазоне (включительно)."""
    rows = {
        d: (amt, pcs, cnt)
        for d, amt, pcs, cnt in db.execute(
            select(Order.delivery_date, func.sum(Order.total_amount), func.sum(Order.total_items),
                   func.count(Order.id))
            .where(Order.delivery_date.between(start, end), Order.status != OrderStatus.CANCELLED)
            .group_by(Order.delivery_date)
        )
    }
    out = []
    day = start
    while day <= end:
        amt, pcs, cnt = rows.get(day, (0, 0, 0))
        out.append({
            "date": day.isoformat(),
            "label": f"{_WEEKDAYS[day.weekday()]} {day.day}",
            "full": f"{_WEEKDAYS[day.weekday()]}, {day.day} {_MONTHS[day.month - 1]}",
            "amount": float(amt or 0), "pieces": int(pcs or 0), "orders": int(cnt or 0),
        })
        day += timedelta(days=1)
    return out


def top_products(db: Session, start: date, end: date, limit: int = 5) -> list[dict]:
    """Самые заказываемые позиции (по штукам) за период."""
    rows = db.execute(
        select(OrderItem.product_name, func.sum(OrderItem.quantity), func.sum(OrderItem.line_total))
        .join(Order)
        .where(Order.delivery_date.between(start, end), Order.status != OrderStatus.CANCELLED)
        .group_by(OrderItem.product_name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(limit)
    ).all()
    return [{"name": n, "qty": int(q), "amount": float(a)} for n, q, a in rows]


def period_summary(db: Session, start: date, end: date) -> dict:
    """Выручка, себестоимость (по снимкам в заказах), валовая прибыль и отмены за период."""
    active = [Order.delivery_date.between(start, end), Order.status != OrderStatus.CANCELLED]
    revenue, cost = db.execute(
        select(func.coalesce(func.sum(OrderItem.line_total), 0),
               func.coalesce(func.sum(OrderItem.unit_cost * OrderItem.quantity), 0))
        .join(Order).where(*active)
    ).one()
    orders = db.scalar(select(func.count(Order.id)).where(*active)) or 0
    cancelled = db.scalar(select(func.count(Order.id)).where(
        Order.delivery_date.between(start, end), Order.status == OrderStatus.CANCELLED)) or 0
    revenue, cost = Decimal(str(revenue)), Decimal(str(cost))
    profit = revenue - cost
    return {
        "revenue": revenue,
        "cost": cost,
        "profit": profit,
        "margin": round(float(profit / revenue * 100), 1) if revenue else 0.0,
        "orders": orders,
        "avg_check": revenue / orders if orders else Decimal("0"),
        "cancelled": cancelled,
        "cancel_rate": round(cancelled / (orders + cancelled) * 100, 1) if (orders + cancelled) else 0.0,
    }


def dashboard(db: Session, today: date) -> dict:
    """Все данные главного экрана администратора."""
    tomorrow = today + timedelta(days=1)
    week_ago = tomorrow - timedelta(days=7)
    kpi, prev = day_kpi(db, tomorrow), day_kpi(db, week_ago)
    last7_start = today - timedelta(days=6)
    from app.services.production_service import branch_status
    status = branch_status(db, tomorrow)
    return {
        "kpi": kpi,
        "branch_status": status,
        "prev": prev,
        "deltas": {
            "amount": delta_percent(kpi.total_amount, prev.total_amount),
            "pieces": delta_percent(kpi.total_items, prev.total_items),
        },
        "series": daily_series(db, today - timedelta(days=6), tomorrow),   # неделя + завтрашний план
        "top": top_products(db, last7_start, today),
        "week": period_summary(db, last7_start, today),
    }
