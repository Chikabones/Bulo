"""
Управление кофейнями-партнёрами: создание с генерацией доступа,
редактирование, блокировка, сброс пароля и статистика заказов.

Пароль хранится только в виде bcrypt-хэша. Открытый пароль возвращается
администратору ОДИН раз — при создании или сбросе — чтобы передать его кофейне.
"""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import now_local
from app.core.security import generate_login, generate_password, hash_password
from app.models import Order, OrderItem, OrderStatus, Partner, User, UserRole
from app.schemas.admin import PartnerCreate, PartnerIn
from app.services.errors import ServiceError, name_taken


def _get(db: Session, partner_id: int) -> Partner:
    p = db.scalar(select(Partner).options(selectinload(Partner.users)).where(Partner.id == partner_id))
    if p is None:
        raise ServiceError("Кофейня не найдена", 404)
    return p


def _check_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    if name_taken(db, Partner, name, exclude_id):
        raise ServiceError(f"Кофейня «{name}» уже зарегистрирована", 409)


def _unique_login(db: Session, base: str) -> str:
    """Свободный логин: zerno, zerno2, zerno3…"""
    login, n = base, 1
    while db.scalar(select(User.id).where(User.login == login)):
        n += 1
        login = f"{base}{n}"
    return login


# ----------------------------- Сводка для списка -----------------------------

def list_partners(db: Session) -> list[dict]:
    """Кофейни со статистикой: заказы и выручка за 30 дней, последний заказ, логин."""
    since = now_local().date() - timedelta(days=30)
    active = Order.status != OrderStatus.CANCELLED
    stats = {
        pid: (cnt, amt, last)
        for pid, cnt, amt, last in db.execute(
            select(Order.partner_id, func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0),
                   func.max(Order.delivery_date))
            .where(active, Order.delivery_date >= since).group_by(Order.partner_id)
        )
    }
    last_any = dict(db.execute(select(Order.partner_id, func.max(Order.delivery_date))
                               .where(active).group_by(Order.partner_id)).all())
    result = []
    for p in db.scalars(select(Partner).options(selectinload(Partner.users)).order_by(Partner.route_order, Partner.name)):
        cnt, amt, _ = stats.get(p.id, (0, 0, None))
        result.append({
            **partner_to_dict(p),
            "orders_30": int(cnt),
            "amount_30": float(amt),
            "last_order": last_any[p.id].isoformat() if last_any.get(p.id) else None,
        })
    return result


def partner_to_dict(p: Partner) -> dict:
    user = next((u for u in p.users if u.role == UserRole.PARTNER), None)
    return {
        "id": p.id, "name": p.name, "legal_name": p.legal_name or "", "address": p.address,
        "delivery_notes": p.delivery_notes or "", "contact_person": p.contact_person, "phone": p.phone,
        "email": p.email or "", "route_order": p.route_order, "is_active": p.is_active,
        "login": user.login if user else None,
        "last_login_at": user.last_login_at.isoformat() if user and user.last_login_at else None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# ----------------------------- Изменение -----------------------------

def create_partner(db: Session, data: PartnerCreate) -> tuple[Partner, str, str]:
    """Создаёт кофейню и учётную запись. Возвращает (кофейня, логин, открытый пароль)."""
    _check_unique_name(db, data.name)
    if data.login:
        if db.scalar(select(User.id).where(User.login == data.login)):
            raise ServiceError(f"Логин «{data.login}» уже занят", 409)
        login = data.login
    else:
        login = _unique_login(db, generate_login(data.name))
    password = generate_password()

    fields = data.model_dump(exclude={"login"})
    partner = Partner(**fields)
    user = User(login=login, password_hash=hash_password(password), role=UserRole.PARTNER,
                full_name=data.contact_person, partner=partner)
    db.add_all([partner, user])
    db.commit()
    return _get(db, partner.id), login, password


def update_partner(db: Session, partner_id: int, data: PartnerIn) -> Partner:
    p = _get(db, partner_id)
    _check_unique_name(db, data.name, exclude_id=p.id)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    # Имя сотрудника в учётке следует за контактным лицом
    for u in p.users:
        u.full_name = data.contact_person
    db.commit()
    return _get(db, p.id)


def set_active(db: Session, partner_id: int, active: bool) -> Partner:
    """
    Блокировка: сотрудники кофейни не смогут войти, а уже открытые сессии
    завершатся при следующем запросе (проверка в get_optional_user).
    """
    p = _get(db, partner_id)
    p.is_active = active
    db.commit()
    return p


def reset_password(db: Session, partner_id: int) -> tuple[str, str]:
    p = _get(db, partner_id)
    user = next((u for u in p.users if u.role == UserRole.PARTNER), None)
    if user is None:
        raise ServiceError("У кофейни нет учётной записи", 409)
    password = generate_password()
    user.password_hash = hash_password(password)
    db.commit()
    return user.login, password


# ----------------------------- Статистика по клиенту -----------------------------

def partner_stats(db: Session, partner_id: int) -> dict:
    """Подробная статистика для карточки кофейни в админке."""
    p = _get(db, partner_id)
    today = now_local().date()
    active = [Order.partner_id == p.id, Order.status != OrderStatus.CANCELLED]

    count, amount, pieces = db.execute(
        select(func.count(Order.id), func.coalesce(func.sum(Order.total_amount), 0),
               func.coalesce(func.sum(Order.total_items), 0)).where(*active)
    ).one()
    cancelled = db.scalar(select(func.count(Order.id)).where(Order.partner_id == p.id,
                                                             Order.status == OrderStatus.CANCELLED)) or 0

    # Выручка по дням за 14 дней (для мини-графика)
    start = today - timedelta(days=13)
    by_day = dict(db.execute(
        select(Order.delivery_date, func.sum(Order.total_amount))
        .where(*active, Order.delivery_date >= start, Order.delivery_date <= today + timedelta(days=1))
        .group_by(Order.delivery_date)
    ).all())
    days = [start + timedelta(days=i) for i in range(15)]
    chart = [{"date": d.isoformat(), "amount": float(by_day.get(d, 0))} for d in days]

    top = db.execute(
        select(OrderItem.product_name, func.sum(OrderItem.quantity), func.sum(OrderItem.line_total))
        .join(Order).where(*active)
        .group_by(OrderItem.product_name).order_by(func.sum(OrderItem.quantity).desc()).limit(5)
    ).all()

    recent = db.scalars(select(Order).where(Order.partner_id == p.id)
                        .order_by(Order.delivery_date.desc(), Order.id.desc()).limit(10)).all()
    return {
        "partner": p,
        "orders": int(count),
        "cancelled": int(cancelled),
        "amount": Decimal(str(amount)),
        "pieces": int(pieces),
        "avg_check": Decimal(str(amount)) / count if count else Decimal("0"),
        "chart": chart,
        "chart_max": max((c["amount"] for c in chart), default=0) or 1,
        "top": [{"name": n, "qty": int(q), "amount": Decimal(str(a))} for n, q, a in top],
        "recent": recent,
    }
