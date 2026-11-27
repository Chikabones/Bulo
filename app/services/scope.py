"""
Область видимости кофейни: к каким филиалам пользователь имеет доступ.

  • branch_staff     — только свой филиал (branch_id из учётной записи);
  • network_manager  — все филиалы своей сети (network_id из учётной записи).

Все проверки выполняются на сервере. Чужой филиал или заказ для пользователя
«не существует» (404), чтобы нельзя было перебором узнать чужие id.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Branch, Order, User, UserRole, WriteOff
from app.services.errors import ServiceError


def visible_branches(db: Session, user: User, only_active: bool = False) -> list[Branch]:
    """Филиалы, доступные пользователю-кофейне (по порядку маршрута)."""
    q = select(Branch).options(selectinload(Branch.network)).order_by(Branch.route_order, Branch.name)
    if user.role == UserRole.BRANCH_STAFF:
        q = q.where(Branch.id == user.branch_id)
    elif user.role == UserRole.NETWORK_MANAGER:
        q = q.where(Branch.network_id == user.network_id)
    else:
        raise ServiceError("Раздел доступен только кофейням", 403)
    if only_active:
        q = q.where(Branch.is_active.is_(True))
    return list(db.scalars(q))


def can_access_branch(user: User, branch: Branch) -> bool:
    if user.role == UserRole.BRANCH_STAFF:
        return branch.id == user.branch_id
    if user.role == UserRole.NETWORK_MANAGER:
        return branch.network_id == user.network_id
    return False


def resolve_branch(db: Session, user: User, branch_id: int | None, for_write: bool = False) -> Branch:
    """
    Филиал, от имени которого работает пользователь.
    Бариста всегда работает за свой филиал; управляющий сети выбирает филиал переключателем
    (по умолчанию — первый активный). Для записи (заказ, списание) филиал должен быть активен.
    """
    if user.role == UserRole.BRANCH_STAFF:
        if branch_id not in (None, user.branch_id):
            raise ServiceError("Филиал не найден", 404)
        branch = db.get(Branch, user.branch_id)
    elif user.role == UserRole.NETWORK_MANAGER:
        if branch_id is None:
            active = visible_branches(db, user, only_active=True)
            if not active:
                raise ServiceError("В вашей сети нет активных филиалов. Добавьте точку в разделе «Филиалы»", 409)
            branch = active[0]
        else:
            branch = db.get(Branch, branch_id)
            if branch is None or branch.network_id != user.network_id:
                raise ServiceError("Филиал не найден", 404)
    else:
        raise ServiceError("Раздел доступен только кофейням", 403)
    if for_write and not branch.is_active:
        raise ServiceError(f"Филиал «{branch.name}» отключён — оформление недоступно", 409)
    return branch


def get_visible_order(db: Session, user: User, order_id: int, *options) -> Order:
    """Заказ, который пользователь-кофейня имеет право видеть (иначе 404)."""
    order = db.scalar(select(Order).options(selectinload(Order.branch), *options).where(Order.id == order_id))
    if order is None or not can_access_branch(user, order.branch):
        raise ServiceError("Заказ не найден", 404)
    return order


def get_visible_write_off(db: Session, user: User, write_off_id: int) -> WriteOff:
    w = db.scalar(select(WriteOff).options(selectinload(WriteOff.branch)).where(WriteOff.id == write_off_id))
    if w is None or not can_access_branch(user, w.branch):
        raise ServiceError("Списание не найдено", 404)
    return w
