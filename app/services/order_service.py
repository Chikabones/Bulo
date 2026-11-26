"""
Бизнес-логика заказов кофеен-партнёров.

Все правила проверяются здесь, на сервере, независимо от интерфейса:
  1. заказ на дату D принимается до (D − 1) 22:00 по Бишкеку;
  2. у кофейни не более одного неотменённого заказа на дату;
  3. изделие должно быть в каталоге и не в стоп-листе;
  4. количество — не меньше минимальной партии и кратно шагу заказа;
  5. изменить или отменить заказ можно, пока он «Принят» и дедлайн не наступил.
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core import deadline
from app.core.formatting import date_human
from app.models import Order, OrderItem, OrderStatus, OrderStatusHistory, Product, TechCard, User
from app.models.base import utcnow
from app.schemas.order import OrderCreate, OrderItemIn, OrderUpdate
from app.services.costing_service import unit_cost
from app.services.errors import ServiceError

# Сколько дней вперёд партнёр может планировать доставку
BOOKING_HORIZON_DAYS = 7


# Ошибка бизнес-правила (историческое имя в модуле заказов)
OrderError = ServiceError


# ----------------------------- Чтение -----------------------------

def get_partner_order(db: Session, partner_id: int, order_id: int) -> Order:
    """Заказ своей кофейни (чужой заказ для партнёра «не существует»)."""
    order = db.scalar(
        select(Order).options(selectinload(Order.items))
        .where(Order.id == order_id, Order.partner_id == partner_id)
    )
    if order is None:
        raise OrderError("Заказ не найден", 404)
    return order


def active_order_for_date(db: Session, partner_id: int, delivery_date: date) -> Order | None:
    """Неотменённый заказ кофейни на дату (по правилу он максимум один)."""
    return db.scalar(
        select(Order).options(selectinload(Order.items))
        .where(Order.partner_id == partner_id, Order.delivery_date == delivery_date,
               Order.status != OrderStatus.CANCELLED)
    )


def last_order(db: Session, partner_id: int) -> Order | None:
    """Последний неотменённый заказ кофейни — для кнопки «Повторить прошлый заказ»."""
    return db.scalar(
        select(Order).options(selectinload(Order.items).selectinload(OrderItem.product))
        .where(Order.partner_id == partner_id, Order.status != OrderStatus.CANCELLED)
        .order_by(Order.delivery_date.desc(), Order.id.desc())
        .limit(1)
    )


def is_editable(order: Order) -> bool:
    """Можно ли ещё изменить или отменить заказ."""
    return order.status == OrderStatus.ACCEPTED and deadline.is_order_open(order.delivery_date)


def booking_dates(db: Session, partner_id: int) -> list[dict]:
    """
    Даты доставки для выбора в интерфейсе: завтра + горизонт планирования.
    Для каждой — открыт ли приём, сколько секунд до дедлайна и есть ли уже заказ.
    """
    now = deadline.now_local()
    first = now.date() + timedelta(days=1)
    days = [first + timedelta(days=i) for i in range(BOOKING_HORIZON_DAYS)]
    existing = {
        o.delivery_date: o
        for o in db.scalars(
            select(Order).where(Order.partner_id == partner_id, Order.delivery_date.in_(days),
                                Order.status != OrderStatus.CANCELLED)
        )
    }
    result = []
    for d in days:
        o = existing.get(d)
        result.append({
            "date": d.isoformat(),
            "label": "Завтра" if d == first else ("Послезавтра" if d == first + timedelta(days=1) else date_human(d)),
            "day": d.day,
            "weekday": ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"][d.weekday()],
            "human": date_human(d),
            "open": deadline.is_order_open(d, now),
            "seconds_left": deadline.seconds_left(d, now),
            "deadline": deadline.deadline_for(d).isoformat(),
            "order": None if o is None else {
                "id": o.id, "number": o.number, "status": o.status, "status_label": o.status_label,
                "editable": o.status == OrderStatus.ACCEPTED and deadline.is_order_open(d, now),
                "total_items": o.total_items, "total_amount": float(o.total_amount),
            },
        })
    return result


def history(db: Session, partner_id: int, date_from: date | None, date_to: date | None,
            status: str | None, page: int = 1, per_page: int = 20) -> dict:
    """
    История заказов кофейни с фильтрами по дате доставки и статусу.
    Возвращает страницу заказов и итоги по ВСЕЙ выборке (отменённые в сумму не входят).
    """
    conds = [Order.partner_id == partner_id]
    if date_from:
        conds.append(Order.delivery_date >= date_from)
    if date_to:
        conds.append(Order.delivery_date <= date_to)
    if status:
        conds.append(Order.status == status)

    total = db.scalar(select(func.count(Order.id)).where(*conds)) or 0
    sums = db.execute(
        select(func.coalesce(func.sum(Order.total_amount), 0), func.coalesce(func.sum(Order.total_items), 0))
        .where(*conds, Order.status != OrderStatus.CANCELLED)
    ).one()
    orders = db.scalars(
        select(Order).options(selectinload(Order.items))
        .where(*conds)
        .order_by(Order.delivery_date.desc(), Order.id.desc())
        .offset((page - 1) * per_page).limit(per_page)
    ).all()
    return {
        "items": orders,
        "page": page,
        "pages": max(1, -(-total // per_page)),  # деление с округлением вверх
        "total": total,
        "summary": {"amount": float(sums[0]), "pieces": int(sums[1])},
    }


def partner_stats(db: Session, partner_id: int) -> dict:
    """Статистика для профиля кофейни: всего заказов, сумма за 30 дней, средний чек, любимая позиция."""
    active = [Order.partner_id == partner_id, Order.status != OrderStatus.CANCELLED]
    since = deadline.now_local().date() - timedelta(days=30)
    count, amount = db.execute(select(func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0))
                               .where(*active)).one()
    amount_30 = db.scalar(select(func.coalesce(func.sum(Order.total_amount), 0))
                          .where(*active, Order.delivery_date >= since))
    favorite = db.execute(
        select(OrderItem.product_name, func.sum(OrderItem.quantity).label("q"))
        .join(Order).where(*active)
        .group_by(OrderItem.product_name).order_by(func.sum(OrderItem.quantity).desc()).limit(1)
    ).first()
    first = db.scalar(select(func.min(Order.delivery_date)).where(*active))
    return {
        "orders": int(count),
        "amount_total": Decimal(str(amount)),
        "amount_30": Decimal(str(amount_30)),
        "avg_check": (Decimal(str(amount)) / count) if count else Decimal("0"),
        "favorite": favorite[0] if favorite else None,
        "favorite_qty": int(favorite[1]) if favorite else 0,
        "since": first,
    }


# ----------------------------- Проверки -----------------------------

def _check_deadline(delivery_date: date) -> None:
    today = deadline.now_local().date()
    if delivery_date <= today:
        raise OrderError("Доставку можно заказать начиная с завтрашнего дня")
    if delivery_date > today + timedelta(days=BOOKING_HORIZON_DAYS):
        raise OrderError(f"Заказ можно оформить максимум на {BOOKING_HORIZON_DAYS} дней вперёд")
    if not deadline.is_order_open(delivery_date):
        dl = deadline.deadline_for(delivery_date)
        raise OrderError(
            f"Приём заказов на {date_human(delivery_date)} закрыт в {dl:%H:%M} "
            f"{date_human(dl.date())}. Оформите заказ на следующий день",
            409,
        )


def _build_items(db: Session, items: list[OrderItemIn]) -> list[OrderItem]:
    """Проверяет позиции корзины и создаёт строки заказа со снимком цены и себестоимости."""
    ids = [i.product_id for i in items]
    products = {
        p.id: p
        for p in db.scalars(
            select(Product)
            .options(selectinload(Product.tech_card).selectinload(TechCard.items))
            .where(Product.id.in_(ids))
        )
    }
    rows: list[OrderItem] = []
    for item in items:
        p = products.get(item.product_id)
        if p is None or p.is_archived:
            raise OrderError("Одна из позиций больше не продаётся. Обновите каталог")
        if not p.is_available:
            raise OrderError(f"«{p.name}» сейчас в стоп-листе. Удалите позицию из корзины")
        if item.quantity < p.min_qty:
            raise OrderError(f"«{p.name}»: минимальная партия — {p.min_qty} шт")
        if item.quantity % p.order_step:
            raise OrderError(f"«{p.name}»: количество должно быть кратно {p.order_step} шт")
        price = Decimal(p.wholesale_price)
        rows.append(OrderItem(
            product_id=p.id, product_name=p.name, unit_price=price,
            unit_cost=unit_cost(p.tech_card), quantity=item.quantity, line_total=price * item.quantity,
        ))
    return rows


def _next_number(db: Session, delivery_date: date) -> str:
    """Номер заказа вида BULO-261128-0004 (сквозной в пределах даты доставки)."""
    prefix = f"BULO-{delivery_date:%y%m%d}-"
    last = db.scalar(
        select(Order.number).where(Order.number.like(prefix + "%")).order_by(Order.number.desc()).limit(1)
    )
    seq = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{seq:04d}"


def _log(order: Order, src: str | None, dst: str, user: User, note: str | None = None) -> None:
    order.history.append(OrderStatusHistory(from_status=src, to_status=dst, changed_by_id=user.id, note=note))


# ----------------------------- Изменение -----------------------------

def create_order(db: Session, user: User, data: OrderCreate) -> Order:
    _check_deadline(data.delivery_date)
    existing = active_order_for_date(db, user.partner_id, data.delivery_date)
    if existing:
        raise OrderError(
            f"На {date_human(data.delivery_date)} уже есть заказ {existing.number}. Измените его вместо нового", 409
        )
    order = Order(
        number=_next_number(db, data.delivery_date),
        partner_id=user.partner_id,
        created_by_id=user.id,
        delivery_date=data.delivery_date,
        status=OrderStatus.ACCEPTED,
        comment=data.comment,
    )
    order.items = _build_items(db, data.items)
    order.recalc_totals()
    _log(order, None, OrderStatus.ACCEPTED, user)
    db.add(order)
    try:
        db.commit()
    except IntegrityError:
        # Сработал уникальный индекс: параллельно (с другого телефона) уже создан заказ на эту дату
        db.rollback()
        raise OrderError("Заказ на эту дату только что оформлен с другого устройства. Обновите страницу", 409)
    db.refresh(order)
    return order


def update_order(db: Session, user: User, order_id: int, data: OrderUpdate) -> Order:
    order = get_partner_order(db, user.partner_id, order_id)
    _ensure_editable(order)
    # Полностью заменяем состав (цены — актуальные на момент правки).
    # Сначала удаляем старые строки и сбрасываем изменения в БД, иначе вставка той же
    # позиции нарушит уникальность (order_id, product_id) до удаления старой строки.
    new_items = _build_items(db, data.items)
    order.items.clear()
    db.flush()
    order.items = new_items
    order.comment = data.comment
    order.recalc_totals()
    order.updated_at = utcnow()
    db.commit()
    db.refresh(order)
    return order


def cancel_order(db: Session, user: User, order_id: int, reason: str | None) -> Order:
    order = get_partner_order(db, user.partner_id, order_id)
    _ensure_editable(order)
    old = order.status
    order.status = OrderStatus.CANCELLED
    order.cancel_reason = (reason or "").strip() or "Отменён кофейней"
    _log(order, old, OrderStatus.CANCELLED, user, order.cancel_reason)
    db.commit()
    return order


def _ensure_editable(order: Order) -> None:
    if order.status != OrderStatus.ACCEPTED:
        raise OrderError(f"Заказ уже в статусе «{order.status_label}» — изменить его нельзя", 409)
    if not deadline.is_order_open(order.delivery_date):
        raise OrderError("Дедлайн 22:00 прошёл — заказ уже передан в цех и не может быть изменён", 409)
