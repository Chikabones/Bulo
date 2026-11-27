"""
Структура клиентов и аккаунты: сети, филиалы, пользователи.

Права (проверяются здесь, на сервере):
  • director / deputy — управляют всеми сетями, филиалами и аккаунтами любых ролей;
    заместитель не может создавать и менять аккаунты гендиректора;
  • network_manager — только филиалы СВОЕЙ сети (создать, изменить, отключить)
    и аккаунты бариста (branch_staff) для этих филиалов;
  • остальные роли сюда доступа не имеют.

Пароль хранится только как bcrypt-хэш; открытый пароль возвращается ОДИН раз —
при создании аккаунта или сбросе, чтобы передать его сотруднику.
"""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import now_local
from app.core.security import generate_login, generate_password, hash_password
from app.models import (
    MANAGEMENT_ROLES, ROLE_LABELS, Branch, Network, NetworkKind, Order, OrderStatus, User, UserRole,
)
from app.schemas.org import BranchIn, NetworkIn, UserCreate, UserUpdate
from app.services.errors import ServiceError, name_taken


def _forbid():
    raise ServiceError("Недостаточно прав", 403)


# ============================= Сети =============================

def network_to_dict(n: Network, stats: dict | None = None) -> dict:
    branches = list(n.branches)
    return {
        "id": n.id, "name": n.name, "kind": n.kind, "is_chain": n.is_chain,
        "contact_person": n.contact_person or "", "phone": n.phone or "", "is_active": n.is_active,
        "branches_total": len(branches), "branches_active": sum(1 for b in branches if b.is_active),
        **(stats or {}),
    }


def list_networks(db: Session) -> list[dict]:
    """Все сети с числом филиалов, управляющих и заказами за 30 дней (для руководства)."""
    since = now_local().date() - timedelta(days=30)
    orders = dict(db.execute(
        select(Branch.network_id, func.count(Order.id)).join(Order)
        .where(Order.delivery_date >= since, Order.status != OrderStatus.CANCELLED)
        .group_by(Branch.network_id)
    ).all())
    managers = dict(db.execute(
        select(User.network_id, func.count(User.id)).where(User.role == UserRole.NETWORK_MANAGER)
        .group_by(User.network_id)
    ).all())
    nets = db.scalars(select(Network).options(selectinload(Network.branches)).order_by(Network.kind, Network.name))
    return [network_to_dict(n, {"orders_30": orders.get(n.id, 0), "managers": managers.get(n.id, 0)}) for n in nets]


def get_network(db: Session, network_id: int) -> Network:
    n = db.scalar(select(Network).options(selectinload(Network.branches)).where(Network.id == network_id))
    if n is None:
        raise ServiceError("Сеть не найдена", 404)
    return n


def save_network(db: Session, data: NetworkIn, network_id: int | None = None) -> Network:
    if name_taken(db, Network, data.name, network_id):
        raise ServiceError(f"Сеть «{data.name}» уже есть", 409)
    n = get_network(db, network_id) if network_id else Network()
    n.name, n.kind, n.contact_person, n.phone = data.name, data.kind, data.contact_person, data.phone
    if network_id is None:
        db.add(n)
    db.commit()
    return get_network(db, n.id)


def set_network_active(db: Session, network_id: int, active: bool) -> Network:
    """Блокировка сети закрывает вход всем её сотрудникам сразу (проверка при каждом запросе)."""
    n = get_network(db, network_id)
    n.is_active = active
    db.commit()
    return n


# ============================= Филиалы =============================

def branch_to_dict(b: Branch) -> dict:
    return {
        "id": b.id, "network_id": b.network_id, "network": b.network.name, "network_is_chain": b.network.is_chain,
        "name": b.name, "display_name": b.display_name, "address": b.address, "phone": b.phone,
        "legal_name": b.legal_name or "", "delivery_notes": b.delivery_notes or "",
        "contact_person": b.contact_person or "", "route_order": b.route_order, "is_active": b.is_active,
        "staff": [user_to_dict(u) for u in sorted(b.users, key=lambda u: u.full_name)],
    }


def _branches_query():
    return select(Branch).options(selectinload(Branch.network), selectinload(Branch.users))


def list_branches(db: Session, actor: User, network_id: int | None = None) -> list[Branch]:
    """Филиалы, которые видит actor (руководство — все или одной сети, управляющий — свои)."""
    q = _branches_query().join(Network).order_by(Network.kind, Network.name, Branch.route_order, Branch.name)
    if actor.role in MANAGEMENT_ROLES or actor.role == UserRole.WORKSHOP:
        if network_id:
            q = q.where(Branch.network_id == network_id)
    elif actor.role == UserRole.NETWORK_MANAGER:
        q = q.where(Branch.network_id == actor.network_id)
    else:
        _forbid()
    return list(db.scalars(q))


def get_branch_for(db: Session, actor: User, branch_id: int) -> Branch:
    """Филиал, который actor может редактировать (чужой для управляющего — «не найден»)."""
    b = db.scalar(_branches_query().where(Branch.id == branch_id))
    if b is None:
        raise ServiceError("Филиал не найден", 404)
    if actor.role in MANAGEMENT_ROLES:
        return b
    if actor.role == UserRole.NETWORK_MANAGER and b.network_id == actor.network_id:
        return b
    raise ServiceError("Филиал не найден", 404)


def save_branch(db: Session, actor: User, data: BranchIn, branch_id: int | None = None) -> Branch:
    """Создать/изменить филиал. Управляющий сети всегда работает только со своей сетью."""
    if actor.role == UserRole.NETWORK_MANAGER:
        network_id = actor.network_id                      # network_id из запроса игнорируем
    elif actor.role in MANAGEMENT_ROLES:
        network_id = data.network_id or (get_branch_for(db, actor, branch_id).network_id if branch_id else None)
        if not network_id:
            raise ServiceError("Укажите сеть филиала", 422)
        get_network(db, network_id)
    else:
        _forbid()

    b = get_branch_for(db, actor, branch_id) if branch_id else Branch(network_id=network_id, is_active=True)
    if branch_id and actor.role == UserRole.NETWORK_MANAGER and b.network_id != actor.network_id:
        raise ServiceError("Филиал не найден", 404)
    if name_taken(db, Branch, data.name, branch_id, extra=(Branch.network_id == network_id,)):
        raise ServiceError(f"Филиал «{data.name}» уже есть в этой сети", 409)

    b.network_id = network_id
    b.name, b.address, b.phone = data.name, data.address, data.phone
    b.delivery_notes = data.delivery_notes
    b.contact_person = data.contact_person
    if actor.role in MANAGEMENT_ROLES:
        b.legal_name = data.legal_name
    if data.route_order is not None and actor.role in MANAGEMENT_ROLES:
        b.route_order = data.route_order
    elif branch_id is None:
        # Новая точка — в конец маршрута курьера (порядок потом поправит руководство)
        b.route_order = (db.scalar(select(func.max(Branch.route_order))) or 0) + 1
    if branch_id is None:
        db.add(b)
    db.commit()
    return get_branch_for(db, actor, b.id)


def set_branch_active(db: Session, actor: User, branch_id: int, active: bool) -> Branch:
    """Временно отключить/включить точку: её бариста не смогут войти, заказы на неё не принимаются."""
    b = get_branch_for(db, actor, branch_id)
    b.is_active = active
    db.commit()
    return b


# ============================= Пользователи =============================

def user_to_dict(u: User) -> dict:
    return {
        "id": u.id, "login": u.login, "full_name": u.full_name, "role": u.role, "role_label": u.role_label,
        "phone": u.phone or "", "is_active": u.is_active,
        "network_id": u.network_id, "network": u.network.name if u.network else None,
        "branch_id": u.branch_id, "branch": u.branch.display_name if u.branch else None,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    }


def list_users(db: Session, actor: User, role: str | None = None, network_id: int | None = None) -> list[dict]:
    q = select(User).options(selectinload(User.network), selectinload(User.branch).selectinload(Branch.network))
    if actor.role in MANAGEMENT_ROLES:
        if role:
            q = q.where(User.role == role)
        if network_id:
            q = q.where(User.network_id == network_id)
    elif actor.role == UserRole.NETWORK_MANAGER:
        q = q.where(User.network_id == actor.network_id, User.role == UserRole.BRANCH_STAFF)
    else:
        _forbid()
    return [user_to_dict(u) for u in db.scalars(q.order_by(User.role, User.full_name))]


def _get_user_for(db: Session, actor: User, user_id: int) -> User:
    u = db.scalar(select(User).options(selectinload(User.network), selectinload(User.branch))
                  .where(User.id == user_id))
    if u is None:
        raise ServiceError("Пользователь не найден", 404)
    if actor.role == UserRole.DIRECTOR:
        return u
    if actor.role == UserRole.DEPUTY:
        if u.role == UserRole.DIRECTOR:
            raise ServiceError("Аккаунт гендиректора может менять только гендиректор", 403)
        return u
    if actor.role == UserRole.NETWORK_MANAGER and u.role == UserRole.BRANCH_STAFF and u.network_id == actor.network_id:
        return u
    raise ServiceError("Пользователь не найден", 404)


def _unique_login(db: Session, base: str) -> str:
    login, n = base, 1
    while db.scalar(select(User.id).where(User.login == login)):
        n += 1
        login = f"{base}{n}"
    return login


def create_user(db: Session, actor: User, data: UserCreate) -> tuple[User, str]:
    """Создаёт аккаунт и возвращает (пользователь, открытый пароль)."""
    role = data.role
    network_id = branch_id = None

    if actor.role == UserRole.NETWORK_MANAGER:
        if role != UserRole.BRANCH_STAFF:
            raise ServiceError("Управляющий сети может создавать только аккаунты бариста", 403)
    elif actor.role in MANAGEMENT_ROLES:
        if role == UserRole.DIRECTOR and actor.role != UserRole.DIRECTOR:
            raise ServiceError("Аккаунт гендиректора может создать только гендиректор", 403)
    else:
        _forbid()

    if role == UserRole.BRANCH_STAFF:
        if not data.branch_id:
            raise ServiceError("Выберите филиал для бариста", 422)
        branch = get_branch_for(db, actor, data.branch_id)        # для управляющего — только своя сеть
        if not branch.is_active:
            raise ServiceError("Филиал отключён — сначала включите его", 409)
        branch_id, network_id = branch.id, branch.network_id
    elif role == UserRole.NETWORK_MANAGER:
        if not data.network_id:
            raise ServiceError("Выберите сеть для управляющего", 422)
        net = get_network(db, data.network_id)
        if net.kind == NetworkKind.INDEPENDENT:
            raise ServiceError("У группы одиночных кофеен нет общего управляющего — создайте аккаунт бариста точки", 422)
        network_id = net.id

    if data.login:
        if db.scalar(select(User.id).where(User.login == data.login)):
            raise ServiceError(f"Логин «{data.login}» уже занят", 409)
        login = data.login
    else:
        hint = branch.name if role == UserRole.BRANCH_STAFF else data.full_name
        base = generate_login(hint)
        if role == UserRole.BRANCH_STAFF:
            base = f"{generate_login(branch.network.name)}_{base}"[:36] if branch.network.is_chain else base
        login = _unique_login(db, base)

    password = generate_password()
    user = User(login=login, password_hash=hash_password(password), role=role, full_name=data.full_name,
                phone=data.phone, network_id=network_id, branch_id=branch_id, created_by_id=actor.id)
    db.add(user)
    db.commit()
    return _get_user_for(db, actor, user.id), password


def update_user(db: Session, actor: User, user_id: int, data: UserUpdate) -> User:
    u = _get_user_for(db, actor, user_id)
    u.full_name, u.phone = data.full_name, data.phone
    db.commit()
    return u


def set_user_active(db: Session, actor: User, user_id: int, active: bool) -> User:
    u = _get_user_for(db, actor, user_id)
    if u.id == actor.id:
        raise ServiceError("Нельзя отключить собственный аккаунт", 409)
    u.is_active = active
    db.commit()
    return u


def reset_password(db: Session, actor: User, user_id: int) -> tuple[User, str]:
    u = _get_user_for(db, actor, user_id)
    password = generate_password()
    u.password_hash = hash_password(password)
    db.commit()
    return u, password


def roles_for(actor: User) -> list[dict]:
    """Какие роли actor может назначать (для выпадающего списка в форме)."""
    if actor.role == UserRole.DIRECTOR:
        roles = list(UserRole)
    elif actor.role == UserRole.DEPUTY:
        roles = [r for r in UserRole if r != UserRole.DIRECTOR]
    elif actor.role == UserRole.NETWORK_MANAGER:
        roles = [UserRole.BRANCH_STAFF]
    else:
        roles = []
    return [{"value": r.value, "label": ROLE_LABELS[r]} for r in roles]
