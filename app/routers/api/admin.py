"""
JSON API цеха и руководства (/api/admin).

Права по группам:
  • require_staff (цех + руководство): производственный план, статусы точек, статусы заказов,
    закупка сырья, списания по точкам;
  • require_management (гендиректор и заместитель): каталог, сырьё и ТТК, сети, филиалы,
    аккаунты пользователей, закрытие смены.

Ошибки бизнес-правил (ServiceError) превращаются в JSON глобальным обработчиком в main.py.
"""
from datetime import date as date_type

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.deadline import now_local
from app.core.deps import require_management, require_staff
from app.database import get_db
from app.models import User, UserRole
from app.schemas.admin import (
    AvailabilityIn, BulkStatusIn, IngredientIn, IngredientPatch, OrderStatusIn, ProcurementIn, ProductIn, ShiftIn,
    StockBulkIn, TechCardIn,
)
from app.schemas.org import ActiveIn, BranchIn, NetworkIn, UserCreate, UserUpdate
from app.services import catalog_service as cs
from app.services import org_service, procurement_service, production_service, tomorrow_service, writeoff_service

router = APIRouter(prefix="/api/admin", tags=["Цех и руководство"], dependencies=[Depends(require_staff)])
mgmt = [Depends(require_management)]


# ============================= Цех + руководство =============================

@router.get("/production", summary="Производственный план на дату доставки")
def production(date: date_type, db: Session = Depends(get_db)):
    return production_service.plan(db, date)


@router.get("/tomorrow", summary="Заказ на завтра: все точки, статусы, сводка и лента событий")
def tomorrow(date: date_type | None = None, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    """По умолчанию — завтра по Бишкеку. Суммы в сомах видит только руководство."""
    return tomorrow_service.overview(db, user, date)


@router.get("/branch-status", summary="Кто отправил заказ на дату, кто нет, кто просрочил")
def branch_status(date: date_type, db: Session = Depends(get_db)):
    return production_service.branch_status(db, date)


@router.post("/production/status", summary="Массовая смена статусов заказов на дату")
def production_status(data: BulkStatusIn, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return production_service.bulk_status(db, data.date, data.to_status, user, data.order_ids)


@router.post("/orders/{order_id}/status", summary="Сменить статус одного заказа")
def order_status(order_id: int, data: OrderStatusIn, user: User = Depends(require_staff),
                 db: Session = Depends(get_db)):
    o = production_service.set_order_status(db, order_id, data.to_status, user, data.note)
    return {"id": o.id, "number": o.number, "status": o.status, "status_label": o.status_label}


@router.post("/procurement", summary="Калькулятор закупки сырья на дату")
def procurement(data: ProcurementIn, db: Session = Depends(get_db)):
    return procurement_service.calculate(db, data.date, data.safety_percent, data.stock)


@router.get("/write-offs", summary="Списания по точкам с фильтрами")
def write_offs(date_from: date_type | None = None, date_to: date_type | None = None,
               network_id: int | None = None, branch_id: int | None = None, db: Session = Depends(get_db)):
    today = now_local().date()
    date_to = date_to or today
    date_from = date_from or date_to
    return writeoff_service.report(db, date_from, date_to, network_id, branch_id)


@router.get("/networks-brief", summary="Сети и филиалы для фильтров")
def networks_brief(user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return {
        "networks": [{"id": n["id"], "name": n["name"], "is_chain": n["is_chain"]} for n in org_service.list_networks(db)],
        "branches": [{"id": b.id, "name": b.display_name, "network_id": b.network_id, "is_active": b.is_active}
                     for b in org_service.list_branches(db, user)],
    }


@router.post("/production/shift", summary="Закрыть / открыть смену (руководство)")
def production_shift(data: ShiftIn, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    return production_service.set_shift(db, data.date, data.closed, user)


# ============================= Только руководство =============================

# ---------- Каталог ----------

@router.get("/categories", summary="Категории выпечки", dependencies=mgmt)
def categories(db: Session = Depends(get_db)):
    return cs.categories(db)


@router.get("/products", summary="Позиции каталога с себестоимостью и маржой", dependencies=mgmt)
def products(archived: bool = False, db: Session = Depends(get_db)):
    return [cs.product_to_dict(p) for p in cs.list_products(db, archived)]


@router.post("/products", status_code=201, summary="Создать позицию", dependencies=mgmt)
def create_product(data: ProductIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.create_product(db, data))


@router.put("/products/{product_id}", summary="Изменить позицию", dependencies=mgmt)
def update_product(product_id: int, data: ProductIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.update_product(db, product_id, data))


@router.patch("/products/{product_id}/availability", summary="Стоп-лист", dependencies=mgmt)
def availability(product_id: int, data: AvailabilityIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_availability(db, product_id, data.is_available))


@router.post("/products/{product_id}/archive", summary="Убрать в архив", dependencies=mgmt)
def archive(product_id: int, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_archived(db, product_id, True))


@router.post("/products/{product_id}/restore", summary="Вернуть из архива", dependencies=mgmt)
def restore(product_id: int, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_archived(db, product_id, False))


# ---------- Сырьё и ТТК ----------

@router.get("/ingredients", summary="Справочник сырья", dependencies=mgmt)
def ingredients(db: Session = Depends(get_db)):
    return cs.list_ingredients(db)


@router.post("/ingredients", status_code=201, summary="Добавить сырьё", dependencies=mgmt)
def create_ingredient(data: IngredientIn, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.create_ingredient(db, data))


@router.put("/ingredients/{ingredient_id}", summary="Изменить сырьё", dependencies=mgmt)
def update_ingredient(ingredient_id: int, data: IngredientIn, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.update_ingredient(db, ingredient_id, data))


@router.patch("/ingredients/{ingredient_id}", summary="Быстро изменить цену или остаток", dependencies=mgmt)
def patch_ingredient(ingredient_id: int, data: IngredientPatch, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.patch_ingredient(db, ingredient_id, data))


@router.delete("/ingredients/{ingredient_id}", status_code=204, summary="Удалить сырьё", dependencies=mgmt)
def delete_ingredient(ingredient_id: int, db: Session = Depends(get_db)):
    cs.delete_ingredient(db, ingredient_id)
    return Response(status_code=204)


@router.put("/ingredients-stock", summary="Сохранить остатки сырья (массово)", dependencies=mgmt)
def save_stock(data: StockBulkIn, db: Session = Depends(get_db)):
    return {"updated": cs.save_stock(db, {i.id: i.stock_qty for i in data.items})}


@router.get("/techcards/{product_id}", summary="ТТК изделия", dependencies=mgmt)
def tech_card(product_id: int, db: Session = Depends(get_db)):
    return cs.tech_card_to_dict(cs.get_product(db, product_id))


@router.put("/techcards/{product_id}", summary="Сохранить ТТК", dependencies=mgmt)
def save_tech_card(product_id: int, data: TechCardIn, db: Session = Depends(get_db)):
    return cs.tech_card_to_dict(cs.save_tech_card(db, product_id, data))


# ---------- Сети ----------

@router.get("/networks", summary="Сети со статистикой", dependencies=mgmt)
def networks(db: Session = Depends(get_db)):
    return org_service.list_networks(db)


@router.post("/networks", status_code=201, summary="Добавить сеть", dependencies=mgmt)
def create_network(data: NetworkIn, db: Session = Depends(get_db)):
    return org_service.network_to_dict(org_service.save_network(db, data))


@router.put("/networks/{network_id}", summary="Изменить сеть", dependencies=mgmt)
def update_network(network_id: int, data: NetworkIn, db: Session = Depends(get_db)):
    return org_service.network_to_dict(org_service.save_network(db, data, network_id))


@router.patch("/networks/{network_id}/active", summary="Заблокировать / разблокировать сеть", dependencies=mgmt)
def network_active(network_id: int, data: ActiveIn, db: Session = Depends(get_db)):
    return org_service.network_to_dict(org_service.set_network_active(db, network_id, data.is_active))


# ---------- Филиалы ----------

@router.get("/branches", summary="Все филиалы (или одной сети)", dependencies=mgmt)
def branches(network_id: int | None = None, user: User = Depends(require_management), db: Session = Depends(get_db)):
    return [org_service.branch_to_dict(b) for b in org_service.list_branches(db, user, network_id)]


@router.post("/branches", status_code=201, summary="Добавить филиал", dependencies=mgmt)
def create_branch(data: BranchIn, user: User = Depends(require_management), db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.save_branch(db, user, data))


@router.put("/branches/{branch_id}", summary="Изменить филиал", dependencies=mgmt)
def update_branch(branch_id: int, data: BranchIn, user: User = Depends(require_management),
                  db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.save_branch(db, user, data, branch_id))


@router.patch("/branches/{branch_id}/active", summary="Отключить / включить филиал", dependencies=mgmt)
def branch_active(branch_id: int, data: ActiveIn, user: User = Depends(require_management),
                  db: Session = Depends(get_db)):
    return org_service.branch_to_dict(org_service.set_branch_active(db, user, branch_id, data.is_active))


# ---------- Пользователи ----------

@router.get("/users", summary="Аккаунты (фильтр по роли и сети)", dependencies=mgmt)
def users(role: UserRole | None = None, network_id: int | None = None,
          user: User = Depends(require_management), db: Session = Depends(get_db)):
    return {"items": org_service.list_users(db, user, role, network_id), "roles": org_service.roles_for(user)}


@router.post("/users", status_code=201, summary="Создать аккаунт (пароль покажется один раз)", dependencies=mgmt)
def create_user(data: UserCreate, user: User = Depends(require_management), db: Session = Depends(get_db)):
    created, password = org_service.create_user(db, user, data)
    return {"user": org_service.user_to_dict(created), "credentials": {"login": created.login, "password": password}}


@router.put("/users/{user_id}", summary="Изменить имя и телефон", dependencies=mgmt)
def update_user(user_id: int, data: UserUpdate, user: User = Depends(require_management),
                db: Session = Depends(get_db)):
    return org_service.user_to_dict(org_service.update_user(db, user, user_id, data))


@router.patch("/users/{user_id}/active", summary="Отключить / включить аккаунт", dependencies=mgmt)
def user_active(user_id: int, data: ActiveIn, user: User = Depends(require_management),
                db: Session = Depends(get_db)):
    return org_service.user_to_dict(org_service.set_user_active(db, user, user_id, data.is_active))


@router.post("/users/{user_id}/reset-password", summary="Сгенерировать новый пароль", dependencies=mgmt)
def user_reset(user_id: int, user: User = Depends(require_management), db: Session = Depends(get_db)):
    u, password = org_service.reset_password(db, user, user_id)
    return {"credentials": {"login": u.login, "password": password}}

