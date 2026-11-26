"""
Калькулятор закупки сырья — ключевая функция цеха.

Алгоритм для выбранной даты доставки:
  1. берём все неотменённые заказы и их позиции;
  2. для каждой позиции по ТТК считаем расход сырья:
        расход = количество_в_рецепте / выход_ТТК × заказано_шт × (1 + потери% / 100)
     (технологические потери увеличивают реальный расход сырья);
  3. суммируем по ингредиентам в «мелких» единицах (г / мл / шт);
  4. переводим в единицы закупки: г → кг, мл → л (÷1000), штуки — как есть;
  5. добавляем страховой запас: нужно = расход × (1 + запас% / 100);
  6. вычитаем остаток на складе: докупить = max(0, нужно − остаток);
     штучное сырьё (яйца) округляем вверх до целого;
  7. бюджет = Σ докупить × цена_за_единицу.

Все вычисления — в Decimal, чтобы не терять точность на деньгах и граммах.
"""
from collections import defaultdict
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.formatting import date_human
from app.models import (
    RECIPE_UNIT_LABELS, UNIT_FACTOR, UNIT_LABELS, AppSetting, Ingredient, Order, OrderItem, OrderStatus, Product,
    TechCard, TechCardItem,
)

_Q3 = Decimal("0.001")
_Q2 = Decimal("0.01")


def default_safety_percent(db: Session) -> int:
    s = db.get(AppSetting, "default_safety_percent")
    try:
        return int(s.value) if s else 5
    except ValueError:
        return 5


def calculate(db: Session, day: date, safety_percent: Decimal,
              stock_overrides: dict[int, Decimal] | None = None) -> dict:
    """Расчёт закупки сырья на дату. stock_overrides — остатки, введённые вручную (id → кол-во)."""
    safety = Decimal(safety_percent)
    overrides = stock_overrides or {}

    items = db.scalars(
        select(OrderItem)
        .join(Order)
        .options(selectinload(OrderItem.product).selectinload(Product.tech_card)
                 .selectinload(TechCard.items).selectinload(TechCardItem.ingredient))
        .where(Order.delivery_date == day, Order.status != OrderStatus.CANCELLED)
    ).all()

    # ingredient_id → расход в мелких единицах; и разбивка по изделиям
    usage: dict[int, Decimal] = defaultdict(Decimal)
    breakdown: dict[int, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    pieces_by_product: dict[str, int] = defaultdict(int)
    no_recipe: set[str] = set()

    for it in items:
        card = it.product.tech_card
        pieces_by_product[it.product_name] += it.quantity
        if card is None or not card.items:
            no_recipe.add(it.product_name)
            continue
        k = Decimal(it.quantity) / card.output_qty * (1 + Decimal(card.waste_percent) / 100)
        for line in card.items:
            amount = Decimal(line.quantity) * k
            usage[line.ingredient_id] += amount
            breakdown[line.ingredient_id][it.product_name] += amount

    ingredients = {i.id: i for i in db.scalars(select(Ingredient).where(Ingredient.id.in_(usage.keys())))}

    rows = []
    for ing_id, small in usage.items():
        ing = ingredients[ing_id]
        factor = UNIT_FACTOR[ing.unit]
        base = small / factor                                   # расход в кг / л / шт
        need = base * (1 + safety / 100)                        # + страховой запас
        stock = Decimal(overrides.get(ing_id, ing.stock_qty))
        to_buy = max(Decimal("0"), need - stock)
        if ing.unit == "pcs":
            to_buy = to_buy.to_integral_value(rounding=ROUND_CEILING)   # яйца — целыми штуками
        price = Decimal(ing.price_per_unit)
        rows.append({
            "ingredient_id": ing.id,
            "name": ing.name,
            "unit": ing.unit,
            "unit_label": UNIT_LABELS[ing.unit],
            "recipe_unit": RECIPE_UNIT_LABELS[ing.unit],
            "usage_small": float(small.quantize(Decimal("0.1"), ROUND_HALF_UP)),   # в г / мл / шт
            "base": float(base.quantize(_Q3, ROUND_HALF_UP)),
            "safety": float((need - base).quantize(_Q3, ROUND_HALF_UP)),
            "need": float(need.quantize(_Q3, ROUND_HALF_UP)),
            "stock": float(stock.quantize(_Q3, ROUND_HALF_UP)),
            "to_buy": float(to_buy.quantize(_Q3, ROUND_HALF_UP)),
            "price": float(price),
            "need_cost": float((need * price).quantize(_Q2, ROUND_HALF_UP)),
            "budget": float((to_buy * price).quantize(_Q2, ROUND_HALF_UP)),
            "enough": to_buy == 0,
            "breakdown": sorted(
                [{"product": name, "amount": float((amt / factor).quantize(_Q3, ROUND_HALF_UP)),
                  "share": float((amt / small * 100).quantize(Decimal("0.1"))) if small else 0.0}
                 for name, amt in breakdown[ing_id].items()],
                key=lambda b: -b["amount"]),
        })
    rows.sort(key=lambda r: (-r["budget"], r["name"]))

    budget = sum((Decimal(str(r["budget"])) for r in rows), Decimal("0"))
    return {
        "date": day.isoformat(),
        "date_human": date_human(day),
        "safety_percent": float(safety),
        "orders": len({it.order_id for it in items}),
        "pieces": sum(pieces_by_product.values()),
        "rows": rows,
        "totals": {
            "budget": float(budget),
            "need_cost": float(sum((Decimal(str(r["need_cost"])) for r in rows), Decimal("0"))),
            "to_buy_count": sum(1 for r in rows if not r["enough"]),
            "ingredients": len(rows),
        },
        "no_recipe": sorted(no_recipe),
    }
