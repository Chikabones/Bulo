"""
JSON API кабинета кофейни (/api/app): роли branch_staff и network_manager.

  • branch_staff работает только за свой филиал — параметр branch_id для него игнорируется
    (или вызывает 404, если указан чужой);
  • network_manager выбирает филиал своей сети переключателем и может управлять точками
    и аккаунтами бариста своей сети.

Статистику кофейням не показываем: только заказы, их статусы и списания.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import now_local
from app.core.deps import require_client, require_manager
from app.database import get_db
from app.models import WRITE_OFF_REASON_LABELS, Category, Order, OrderStatus, Product, User
from app.schemas.order import OrderCancel, OrderCreate, OrderUpdate
from app.schemas.org import ActiveIn, BranchIn, UserCreate, WriteOffCreate
from app.services import order_service, org_service, scope, tomorrow_service, writeoff_service

router = APIRouter(prefix="/api/app", tags=["Кофейня"], dependencies=[Depends(require_client)])


def order_to_dict(o: Order) -> dict:
    """Заказ в формате для фронтенда (без себестоимости — она внутренняя информация цеха)."""
    return {
        "id": o.id,
        "number": o.number,
        "branch_id": o.branch_id,
        "branch": o.branch.display_name if o.branch else "",
        "delivery_date": o.delivery_date.isoformat(),
        "status": o.status,
        "status_label": o.status_label,
        "comment": o.comment or "",
        "total_items": o.total_items,
        "total_amount": float(o.total_amount),
        "editable": order_service.is_editable(o),
        "items": [
            {"product_id": i.product_id, "name": i.product_name, "quantity": i.quantity,
             "unit_price": float(i.unit_price), "line_total": float(i.line_total)}
            for i in o.items
        ],
    }


# ----------------------------- Контекст и каталог -----------------------------

@router.get("/context", summary="Пользователь, его филиалы и роль")
def context(user: User = Depends(require_client), db: Session = Depends(get_db)):
    branches = scope.visible_branches(db, user)
    return {
        "user": {"id": user.id, "full_name": user.full_name, "role": user.role, "role_label": user.role_label},
        "is_manager": user.is_manager,
        "network": {"id": user.network.id, "name": user.network.name, "is_chain": user.network.is_chain},
        "branches": [{"id": b.id, "name": b.name, "display_name": b.display_name, "address": b.address,
                      "is_active": b.is_active} for b in branches],
        "default_branch_id": next((b.id for b in branches if b.is_active), None),
        "reasons": [{"value": k, "label": v} for k, v in WRITE_OFF_REASON_LABELS.items()],
    }


@router.get("/catalog", summary="Каталог продукции для заказа и списаний")
def catalog(db: Session = Depends(get_db)):
    categories = db.scalars(select(Category).order_by(Category.sort_order)).all()
    products = db.scalars(
        select(Product).options(selectinload(Product.category))
        .where(Product.is_archived.is_(False), Product.is_available.is_(True))
        .order_by(Product.sort_order, Product.name)
    ).all()
    used = {p.category_id for p in products}
    return {
        "categories": [{"id": c.id, "slug": c.slug, "name": c.name, "color": c.accent_color}
                       for c in categories if c.id in used],
        "products": [
            {"id": p.id, "name": p.name, "description": p.description or "", "category_id": p.category_id,
             "category_slug": p.category.slug, "color": p.category.accent_color, "weight_g": p.weight_g,
             "order_step": p.order_step, "min_qty": p.min_qty, "price": float(p.wholesale_price),
             "image": p.image_path}
            for p in products
        ],
    }


# ----------------------------- Заказы -----------------------------

@router.get("/delivery-dates", summary="Даты доставки (7 ближайших + выбранная в календаре)")
def delivery_dates(branch_id: int | None = None, extra: date | None = None,
                   user: User = Depends(require_client), db: Session = Depends(get_db)):
    branch = scope.resolve_branch(db, user, branch_id)
    return {"branch_id": branch.id, "branch_active": branch.is_active,
            "horizon_days": order_service.BOOKING_HORIZON_DAYS,
            "dates": order_service.booking_dates(db, branch.id, extra)}


@router.get("/tomorrow", summary="Заказ на завтра по своим точкам (бариста — свой филиал, управляющий — сеть)")
def tomorrow(user: User = Depends(require_client), db: Session = Depends(get_db)):
    return tomorrow_service.branch_overview(db, user)


@router.get("/orders", summary="Мои заявки: история со статусами")
def list_orders(
    branch_id: int | None = Query(None, description="Пусто у управляющего — все филиалы сети"),
    date_from: date | None = None, date_to: date | None = None,
    status: OrderStatus | None = None,
    page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100),
    user: User = Depends(require_client), db: Session = Depends(get_db),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Дата «с» не может быть позже даты «по»")
    if branch_id is None and user.is_manager:
        ids = [b.id for b in scope.visible_branches(db, user)]
    else:
        ids = [scope.resolve_branch(db, user, branch_id).id]
    result = order_service.history(db, ids, date_from, date_to, status, page, per_page)
    result["items"] = [order_to_dict(o) for o in result["items"]]
    return result


@router.get("/orders/last", summary="Последний заказ филиала (для «Повторить»)")
def last_order(branch_id: int | None = None, user: User = Depends(require_client), db: Session = Depends(get_db)):
    branch = scope.resolve_branch(db, user, branch_id)
    o = order_service.last_order(db, branch.id)
    if o is None:
        raise HTTPException(404, "У филиала ещё не было заказов — повторять нечего")
    return order_to_dict(o)


@router.get("/orders/{order_id}", summary="Заказ своего филиала / своей сети")
def get_order(order_id: int, user: User = Depends(require_client), db: Session = Depends(get_db)):
    return order_to_dict(scope.get_visible_order(db, user, order_id, selectinload(Order.items)))


@router.post("/orders", status_code=201, summary="Отправить заказ")
def create_order(data: OrderCreate, user: User = Depends(require_client), db: Session = Depends(get_db)):
    branch = scope.resolve_branch(db, user, data.branch_id, for_write=True)
    return order_to_dict(order_service.create_order(db, user, branch, data))


@router.put("/orders/{order_id}", summary="Обновить заказ (пока «Принят» и до дедлайна)")
def update_order(order_id: int, data: OrderUpdate, user: User = Depends(require_client),
                 db: Session = Depends(get_db)):
    order = scope.get_visible_order(db, user, order_id, selectinload(Order.items))
    return order_to_dict(order_service.update_order(db, user, order, data))


@router.post("/orders/{order_id}/cancel", summary="Отменить заказ (пока «Принят» и до дедлайна)")
def cancel_order(order_id: int, data: OrderCancel, user: User = Depends(require_client),
                 db: Session = Depends(get_db)):
    order = scope.get_visible_order(db, user, order_id, selectinload(Order.items))
    return order_to_dict(order_service.cancel_order(db, user, order, data.reason))


# ----------------------------- Списания -----------------------------

@router.get("/write-offs", summary="Списания филиала за период")
def list_write_offs(branch_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
                    user: User = Depends(require_client), db: Session = Depends(get_db)):
    today = now_local().date()
    date_to = date_to or today
    date_from = date_from or (date_to - timedelta(days=6))
    if date_from > date_to:
        raise HTTPException(422, "Дата «с» не может быть позже даты «по»")
    branch = scope.resolve_branch(db, user, branch_id)
    rows = writeoff_service.list_for_branches(db, [branch.id], date_from, date_to)
    return {"branch_id": branch.id, "items": [writeoff_service.to_dict(w) for w in rows],
            "backdate_days": writeoff_service.BACKDATE_DAYS}


@router.post("/write-offs", status_code=201, summary="Отправить списания за смену")
def create_write_offs(data: WriteOffCreate, user: User = Depends(require_client), db: Session = Depends(get_db)):
    branch = scope.resolve_branch(db, user, data.branch_id, for_write=True)
    rows = writeoff_service.create(db, user, branch, data)
    return {"created": len(rows), "quantity": sum(w.quantity for w in rows)}


@router.delete("/write-offs/{write_off_id}", status_code=204, summary="Удалить ошибочную строку (в тот же день)")
def delete_write_off(write_off_id: int, user: User = Depends(require_client), db: Session = Depends(get_db)):
    writeoff_service.delete(db, user, scope.get_visible_write_off(db, user, write_off_id))
    return Response(status_code=204)


# ----------------------------- Филиалы сети (только управляющий) -----------------------------

@router.get("/branches", summary="Мои филиалы и их бариста")
def my_branches(user: User = Depends(require_manager), db: Session = Depends(get_db)):
    return [org_service.branch_to_dict(b) for b in org_service.list_branches(db, user)]


@router.post("/branches", status_code=201, summary="Добавить филиал в свою сеть")
def add_branch(data: BranchIn, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.save_branch(db, user, data))


@router.put("/branches/{branch_id}", summary="Изменить свой филиал")
def edit_branch(branch_id: int, data: BranchIn, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.save_branch(db, user, data, branch_id))


@router.patch("/branches/{branch_id}/active", summary="Временно отключить / включить филиал")
def toggle_branch(branch_id: int, data: ActiveIn, user: User = Depends(require_manager),
                  db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.set_branch_active(db, user, branch_id, data.is_active))


@router.post("/staff", status_code=201, summary="Выдать логин и пароль бариста своего филиала")
def add_staff(data: UserCreate, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    created, password = org_service.create_user(db, user, data)
    return {"user": org_service.user_to_dict(created),
            "credentials": {"login": created.login, "password": password}}


@router.post("/staff/{user_id}/reset-password", summary="Новый пароль для бариста своей сети")
def staff_reset(user_id: int, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    u, password = org_service.reset_password(db, user, user_id)
    return {"credentials": {"login": u.login, "password": password}}


@router.patch("/staff/{user_id}/active", summary="Отключить / включить аккаунт бариста")
def staff_active(user_id: int, data: ActiveIn, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    return org_service.user_to_dict(org_service.set_user_active(db, user, user_id, data.is_active))
