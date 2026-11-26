"""
JSON API кабинета партнёра: каталог, даты доставки, оформление / изменение / отмена заказа.
Все эндпоинты доступны только роли «партнёр» и работают только с данными своей кофейни.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Category, Order, OrderStatus, Product, User
from app.schemas.order import OrderCancel, OrderCreate, OrderUpdate
from app.core.deps import require_partner
from app.services import order_service
from app.services.order_service import OrderError

router = APIRouter(prefix="/api/partner", tags=["Партнёр"])


def _raise(e: OrderError):
    raise HTTPException(e.status_code, e.message)


def order_to_dict(o: Order) -> dict:
    """Заказ в формате для фронтенда."""
    return {
        "id": o.id,
        "number": o.number,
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


@router.get("/catalog", summary="Каталог продукции для заказа")
def catalog(user: User = Depends(require_partner), db: Session = Depends(get_db)):
    """Категории и доступные позиции (без архивных и без стоп-листа)."""
    categories = db.scalars(select(Category).order_by(Category.sort_order)).all()
    products = db.scalars(
        select(Product).options(selectinload(Product.category))
        .where(Product.is_archived.is_(False), Product.is_available.is_(True))
        .order_by(Product.sort_order, Product.name)
    ).all()
    used = {p.category_id for p in products}
    return {
        "categories": [
            {"id": c.id, "slug": c.slug, "name": c.name, "color": c.accent_color}
            for c in categories if c.id in used
        ],
        "products": [
            {
                "id": p.id, "name": p.name, "description": p.description or "",
                "category_id": p.category_id, "category_slug": p.category.slug,
                "color": p.category.accent_color, "weight_g": p.weight_g,
                "order_step": p.order_step, "min_qty": p.min_qty,
                "price": float(p.wholesale_price), "image": p.image_path,
            }
            for p in products
        ],
    }


@router.get("/delivery-dates", summary="Даты доставки, дедлайны и существующие заказы")
def delivery_dates(user: User = Depends(require_partner), db: Session = Depends(get_db)):
    return {"dates": order_service.booking_dates(db, user.partner_id)}


@router.get("/orders", summary="История заказов с фильтрами и итогами")
def list_orders(
    date_from: date | None = Query(None, description="Доставка с (включительно)"),
    date_to: date | None = Query(None, description="Доставка по (включительно)"),
    status: OrderStatus | None = Query(None, description="Статус заказа"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    user: User = Depends(require_partner),
    db: Session = Depends(get_db),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Дата «с» не может быть позже даты «по»")
    result = order_service.history(db, user.partner_id, date_from, date_to, status, page, per_page)
    result["items"] = [
        {**order_to_dict(o), "items_count": len(o.items)} for o in result["items"]
    ]
    return result


@router.get("/orders/last", summary="Последний заказ (для «Повторить прошлый заказ»)")
def last_order(user: User = Depends(require_partner), db: Session = Depends(get_db)):
    o = order_service.last_order(db, user.partner_id)
    if o is None:
        raise HTTPException(404, "У вас ещё не было заказов — повторять нечего")
    data = order_to_dict(o)
    # Помечаем позиции, которые сейчас нельзя заказать (стоп-лист / архив)
    for row, item in zip(data["items"], o.items):
        row["available"] = item.product.is_available and not item.product.is_archived
    return data


@router.get("/orders/{order_id}", summary="Заказ своей кофейни")
def get_order(order_id: int, user: User = Depends(require_partner), db: Session = Depends(get_db)):
    try:
        return order_to_dict(order_service.get_partner_order(db, user.partner_id, order_id))
    except OrderError as e:
        _raise(e)


@router.post("/orders", status_code=201, summary="Оформить заказ")
def create_order(data: OrderCreate, user: User = Depends(require_partner), db: Session = Depends(get_db)):
    try:
        return order_to_dict(order_service.create_order(db, user, data))
    except OrderError as e:
        _raise(e)


@router.put("/orders/{order_id}", summary="Изменить заказ (пока «Принят» и до дедлайна)")
def update_order(order_id: int, data: OrderUpdate, user: User = Depends(require_partner),
                 db: Session = Depends(get_db)):
    try:
        return order_to_dict(order_service.update_order(db, user, order_id, data))
    except OrderError as e:
        _raise(e)


@router.post("/orders/{order_id}/cancel", summary="Отменить заказ (пока «Принят» и до дедлайна)")
def cancel_order(order_id: int, data: OrderCancel, user: User = Depends(require_partner),
                 db: Session = Depends(get_db)):
    try:
        return order_to_dict(order_service.cancel_order(db, user, order_id, data.reason))
    except OrderError as e:
        _raise(e)
