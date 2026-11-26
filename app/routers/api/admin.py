"""
JSON API администратора цеха: каталог и стоп-лист, справочник сырья, ТТК, партнёры.
Все эндпоинты доступны только роли «admin» (зависимость require_admin на уровне роутера).
Ошибки бизнес-правил (ServiceError) превращаются в JSON глобальным обработчиком в main.py.
"""
from datetime import date as date_type

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.database import get_db
from app.models import User
from app.schemas.admin import (
    AvailabilityIn, BulkStatusIn, IngredientIn, IngredientPatch, OrderStatusIn, PartnerCreate, PartnerIn,
    PartnerStatusIn, ProcurementIn, ProductIn, ShiftIn, StockBulkIn, TechCardIn,
)
from app.services import catalog_service as cs
from app.services import partner_service as ps
from app.services import procurement_service, production_service

router = APIRouter(prefix="/api/admin", tags=["Администратор"], dependencies=[Depends(require_admin)])


# ----------------------------- Каталог -----------------------------

@router.get("/categories", summary="Категории выпечки")
def categories(db: Session = Depends(get_db)):
    return cs.categories(db)


@router.get("/products", summary="Позиции каталога с себестоимостью и маржой")
def products(archived: bool = False, db: Session = Depends(get_db)):
    return [cs.product_to_dict(p) for p in cs.list_products(db, archived)]


@router.post("/products", status_code=201, summary="Создать позицию")
def create_product(data: ProductIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.create_product(db, data))


@router.put("/products/{product_id}", summary="Изменить позицию")
def update_product(product_id: int, data: ProductIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.update_product(db, product_id, data))


@router.patch("/products/{product_id}/availability", summary="Стоп-лист: скрыть / вернуть в продажу")
def availability(product_id: int, data: AvailabilityIn, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_availability(db, product_id, data.is_available))


@router.post("/products/{product_id}/archive", summary="Убрать в архив")
def archive(product_id: int, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_archived(db, product_id, True))


@router.post("/products/{product_id}/restore", summary="Вернуть из архива")
def restore(product_id: int, db: Session = Depends(get_db)):
    return cs.product_to_dict(cs.set_archived(db, product_id, False))


# ----------------------------- Сырьё -----------------------------

@router.get("/ingredients", summary="Справочник сырья")
def ingredients(db: Session = Depends(get_db)):
    return cs.list_ingredients(db)


@router.post("/ingredients", status_code=201, summary="Добавить сырьё")
def create_ingredient(data: IngredientIn, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.create_ingredient(db, data))


@router.put("/ingredients/{ingredient_id}", summary="Изменить сырьё")
def update_ingredient(ingredient_id: int, data: IngredientIn, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.update_ingredient(db, ingredient_id, data))


@router.patch("/ingredients/{ingredient_id}", summary="Быстро изменить цену или остаток")
def patch_ingredient(ingredient_id: int, data: IngredientPatch, db: Session = Depends(get_db)):
    return cs.ingredient_to_dict(cs.patch_ingredient(db, ingredient_id, data))


@router.delete("/ingredients/{ingredient_id}", status_code=204, summary="Удалить (если не используется в ТТК)")
def delete_ingredient(ingredient_id: int, db: Session = Depends(get_db)):
    cs.delete_ingredient(db, ingredient_id)
    return Response(status_code=204)


# ----------------------------- ТТК -----------------------------

@router.get("/techcards/{product_id}", summary="ТТК изделия с расчётом себестоимости")
def tech_card(product_id: int, db: Session = Depends(get_db)):
    return cs.tech_card_to_dict(cs.get_product(db, product_id))


@router.put("/techcards/{product_id}", summary="Сохранить ТТК")
def save_tech_card(product_id: int, data: TechCardIn, db: Session = Depends(get_db)):
    return cs.tech_card_to_dict(cs.save_tech_card(db, product_id, data))


# ----------------------------- Партнёры -----------------------------

@router.get("/partners", summary="Кофейни со статистикой за 30 дней")
def partners(db: Session = Depends(get_db)):
    return ps.list_partners(db)


@router.post("/partners", status_code=201, summary="Добавить кофейню и сгенерировать доступ")
def create_partner(data: PartnerCreate, db: Session = Depends(get_db)):
    partner, login, password = ps.create_partner(db, data)
    # Пароль в открытом виде возвращается только здесь — один раз
    return {"partner": ps.partner_to_dict(partner), "credentials": {"login": login, "password": password}}


@router.put("/partners/{partner_id}", summary="Изменить данные кофейни")
def update_partner(partner_id: int, data: PartnerIn, db: Session = Depends(get_db)):
    return ps.partner_to_dict(ps.update_partner(db, partner_id, data))


@router.patch("/partners/{partner_id}/status", summary="Заблокировать / разблокировать")
def partner_status(partner_id: int, data: PartnerStatusIn, db: Session = Depends(get_db)):
    p = ps.set_active(db, partner_id, data.is_active)
    return ps.partner_to_dict(p)


@router.post("/partners/{partner_id}/reset-password", summary="Сгенерировать новый пароль")
def reset_password(partner_id: int, db: Session = Depends(get_db)):
    login, password = ps.reset_password(db, partner_id)
    return {"credentials": {"login": login, "password": password}}


# ----------------------------- Производство -----------------------------

@router.get("/production", summary="Производственный план на дату доставки")
def production(date: date_type, db: Session = Depends(get_db)):
    return production_service.plan(db, date)


@router.post("/production/status", summary="Массовая смена статусов заказов на дату")
def production_status(data: BulkStatusIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    return production_service.bulk_status(db, data.date, data.to_status, user, data.order_ids)


@router.post("/orders/{order_id}/status", summary="Сменить статус одного заказа")
def order_status(order_id: int, data: OrderStatusIn, user: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    o = production_service.set_order_status(db, order_id, data.to_status, user, data.note)
    return {"id": o.id, "number": o.number, "status": o.status, "status_label": o.status_label}


@router.post("/production/shift", summary="Закрыть / открыть смену")
def production_shift(data: ShiftIn, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    return production_service.set_shift(db, data.date, data.closed, user)


# ----------------------------- Закупка сырья -----------------------------

@router.post("/procurement", summary="Калькулятор закупки сырья на дату")
def procurement(data: ProcurementIn, db: Session = Depends(get_db)):
    return procurement_service.calculate(db, data.date, data.safety_percent, data.stock)


@router.put("/ingredients-stock", summary="Сохранить остатки сырья на складе (массово)")
def save_stock(data: StockBulkIn, db: Session = Depends(get_db)):
    return {"updated": cs.save_stock(db, {i.id: i.stock_qty for i in data.items})}
