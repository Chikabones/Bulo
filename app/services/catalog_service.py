"""
Управление каталогом: продукция, стоп-лист, справочник сырья и ТТК.
"""
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    RECIPE_UNIT_LABELS, UNIT_LABELS, Category, Ingredient, Product, TechCard, TechCardItem,
)
from app.schemas.admin import IngredientIn, IngredientPatch, ProductIn, TechCardIn
from app.services.costing_service import line_cost, product_margin
from app.services.errors import ServiceError, name_taken

# Пороги маржинальности для цветовой индикации (в процентах)
MARGIN_LOW = Decimal("35")   # ниже — красный: позицию стоит пересчитать
MARGIN_GOOD = Decimal("50")  # выше — зелёный


def margin_level(percent: Decimal) -> str:
    if percent < MARGIN_LOW:
        return "low"
    return "good" if percent >= MARGIN_GOOD else "mid"


# ----------------------------- Продукция -----------------------------

def _products_query():
    return select(Product).options(
        selectinload(Product.category),
        selectinload(Product.tech_card).selectinload(TechCard.items).selectinload(TechCardItem.ingredient),
    )


def product_to_dict(p: Product) -> dict:
    m = product_margin(p)
    return {
        "id": p.id, "name": p.name, "description": p.description or "",
        "category_id": p.category_id, "category": p.category.name, "category_slug": p.category.slug,
        "color": p.category.accent_color, "weight_g": p.weight_g, "order_step": p.order_step,
        "min_qty": p.min_qty, "wholesale_price": float(p.wholesale_price),
        "is_available": p.is_available, "is_archived": p.is_archived,
        "cost": float(m.cost), "profit": float(m.profit), "margin_percent": float(m.margin_percent),
        "margin_level": margin_level(m.margin_percent),
        "has_recipe": bool(p.tech_card and p.tech_card.items),
    }


def list_products(db: Session, archived: bool = False) -> list[Product]:
    return db.scalars(_products_query().where(Product.is_archived.is_(archived))
                      .order_by(Product.sort_order, Product.name)).all()


def get_product(db: Session, product_id: int) -> Product:
    p = db.scalar(_products_query().where(Product.id == product_id))
    if p is None:
        raise ServiceError("Позиция не найдена", 404)
    return p


def _check_unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    if name_taken(db, Product, name, exclude_id, extra=(Product.is_archived.is_(False),)):
        raise ServiceError(f"Позиция «{name}» уже есть в каталоге", 409)


def _check_category(db: Session, category_id: int) -> None:
    if db.get(Category, category_id) is None:
        raise ServiceError("Категория не найдена", 400)


def create_product(db: Session, data: ProductIn) -> Product:
    _check_unique_name(db, data.name)
    _check_category(db, data.category_id)
    max_sort = db.scalar(select(func.max(Product.sort_order))) or 0
    p = Product(**data.model_dump(), sort_order=max_sort + 1)
    # У каждой позиции сразу есть пустая ТТК — её заполняют в конструкторе
    p.tech_card = TechCard(output_qty=1, waste_percent=Decimal("0"))
    db.add(p)
    db.commit()
    return get_product(db, p.id)


def update_product(db: Session, product_id: int, data: ProductIn) -> Product:
    p = get_product(db, product_id)
    _check_unique_name(db, data.name, exclude_id=p.id)
    _check_category(db, data.category_id)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return get_product(db, p.id)


def set_availability(db: Session, product_id: int, available: bool) -> Product:
    """Стоп-лист: временно скрыть позицию из каталога кофеен (или вернуть)."""
    p = get_product(db, product_id)
    p.is_available = available
    db.commit()
    return p


def set_archived(db: Session, product_id: int, archived: bool) -> Product:
    """
    Архив вместо удаления: позиция пропадает из каталогов, но старые заказы
    и накладные по-прежнему ссылаются на неё.
    """
    p = get_product(db, product_id)
    if not archived:
        _check_unique_name(db, p.name, exclude_id=p.id)
    p.is_archived = archived
    if archived:
        p.is_available = False
    db.commit()
    return p


def categories(db: Session) -> list[dict]:
    return [{"id": c.id, "name": c.name, "slug": c.slug, "color": c.accent_color}
            for c in db.scalars(select(Category).order_by(Category.sort_order))]


# ----------------------------- Сырьё -----------------------------

def usage_counts(db: Session) -> dict[int, list[str]]:
    """В каких изделиях (не из архива) используется каждый ингредиент."""
    rows = db.execute(
        select(TechCardItem.ingredient_id, Product.name)
        .join(TechCard, TechCardItem.tech_card_id == TechCard.id)
        .join(Product, TechCard.product_id == Product.id)
        .where(Product.is_archived.is_(False))
    ).all()
    result: dict[int, list[str]] = {}
    for ing_id, name in rows:
        result.setdefault(ing_id, []).append(name)
    return result


def ingredient_to_dict(i: Ingredient, used_in: list[str] | None = None) -> dict:
    return {
        "id": i.id, "name": i.name, "unit": i.unit, "unit_label": UNIT_LABELS[i.unit],
        "recipe_unit": RECIPE_UNIT_LABELS[i.unit], "price_per_unit": float(i.price_per_unit),
        "stock_qty": float(i.stock_qty), "is_active": i.is_active,
        "used_in": used_in or [], "stock_value": float(Decimal(i.stock_qty) * Decimal(i.price_per_unit)),
    }


def list_ingredients(db: Session) -> list[dict]:
    usage = usage_counts(db)
    return [ingredient_to_dict(i, usage.get(i.id))
            for i in db.scalars(select(Ingredient).order_by(Ingredient.name))]


def _get_ingredient(db: Session, ingredient_id: int) -> Ingredient:
    i = db.get(Ingredient, ingredient_id)
    if i is None:
        raise ServiceError("Ингредиент не найден", 404)
    return i


def _check_unique_ingredient(db: Session, name: str, exclude_id: int | None = None) -> None:
    if name_taken(db, Ingredient, name, exclude_id):
        raise ServiceError(f"«{name}» уже есть в справочнике сырья", 409)


def create_ingredient(db: Session, data: IngredientIn) -> Ingredient:
    _check_unique_ingredient(db, data.name)
    i = Ingredient(**data.model_dump())
    db.add(i)
    db.commit()
    return i


def update_ingredient(db: Session, ingredient_id: int, data: IngredientIn) -> Ingredient:
    i = _get_ingredient(db, ingredient_id)
    _check_unique_ingredient(db, data.name, exclude_id=i.id)
    if data.unit != i.unit and usage_counts(db).get(i.id):
        # Количества в рецептах записаны в г/мл/шт — смена единицы исказила бы все ТТК
        raise ServiceError("Нельзя сменить единицу измерения: ингредиент уже используется в ТТК", 409)
    for k, v in data.model_dump().items():
        setattr(i, k, v)
    db.commit()
    return i


def patch_ingredient(db: Session, ingredient_id: int, data: IngredientPatch) -> Ingredient:
    i = _get_ingredient(db, ingredient_id)
    if data.price_per_unit is not None:
        i.price_per_unit = data.price_per_unit
    if data.stock_qty is not None:
        i.stock_qty = data.stock_qty
    db.commit()
    return i


def save_stock(db: Session, stock: dict[int, Decimal]) -> int:
    """Массовое обновление остатков (из калькулятора закупки после инвентаризации)."""
    found = {i.id: i for i in db.scalars(select(Ingredient).where(Ingredient.id.in_(stock.keys())))}
    if missing := set(stock) - set(found):
        raise ServiceError(f"Ингредиенты не найдены: {sorted(missing)}", 404)
    for ing_id, qty in stock.items():
        found[ing_id].stock_qty = qty
    db.commit()
    return len(stock)


def delete_ingredient(db: Session, ingredient_id: int) -> None:
    i = _get_ingredient(db, ingredient_id)
    in_use = db.scalars(
        select(Product.name).join(TechCard, TechCard.product_id == Product.id)
        .join(TechCardItem, TechCardItem.tech_card_id == TechCard.id)
        .where(TechCardItem.ingredient_id == i.id)
    ).all()
    if in_use:
        raise ServiceError(f"Ингредиент используется в ТТК: {', '.join(in_use)}. Сначала уберите его из рецептов", 409)
    db.delete(i)
    db.commit()


# ----------------------------- ТТК -----------------------------

def tech_card_to_dict(p: Product) -> dict:
    card = p.tech_card
    m = product_margin(p)
    lines = []
    for it in (card.items if card else []):
        cost = line_cost(it.quantity, it.ingredient.unit, it.ingredient.price_per_unit)
        lines.append({
            "ingredient_id": it.ingredient_id, "name": it.ingredient.name, "unit": it.ingredient.unit,
            "recipe_unit": RECIPE_UNIT_LABELS[it.ingredient.unit], "quantity": float(it.quantity),
            "price_per_unit": float(it.ingredient.price_per_unit), "line_cost": float(round(cost, 4)),
        })
    return {
        "product": product_to_dict(p),
        "output_qty": card.output_qty if card else 1,
        "waste_percent": float(card.waste_percent) if card else 0.0,
        "process_notes": (card.process_notes or "") if card else "",
        "items": lines,
        "unit_cost": float(m.cost), "margin_percent": float(m.margin_percent), "profit": float(m.profit),
    }


def save_tech_card(db: Session, product_id: int, data: TechCardIn) -> Product:
    """Сохраняет рецепт целиком (полная замена строк) и возвращает изделие с пересчётом."""
    p = get_product(db, product_id)
    ids = [i.ingredient_id for i in data.items]
    found = set(db.scalars(select(Ingredient.id).where(Ingredient.id.in_(ids))))
    if missing := set(ids) - found:
        raise ServiceError(f"Ингредиенты не найдены: {sorted(missing)}", 400)

    card = p.tech_card or TechCard(product_id=p.id)
    if p.tech_card is None:
        db.add(card)
    card.output_qty = data.output_qty
    card.waste_percent = data.waste_percent
    card.process_notes = data.process_notes
    # Сначала удаляем старые строки (уникальность ingredient в рамках ТТК), затем добавляем новые
    card.items.clear()
    db.flush()
    card.items = [TechCardItem(ingredient_id=i.ingredient_id, quantity=i.quantity) for i in data.items]
    db.commit()
    db.expire_all()
    return get_product(db, p.id)
