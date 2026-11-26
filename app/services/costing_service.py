"""
Расчёт себестоимости изделий по ТТК.

Формула себестоимости ОДНОГО изделия:
    сырьё = Σ (количество_в_рецепте / k × цена_за_единицу),
            где k = 1000 для кг и л (г → кг, мл → л), k = 1 для штук;
    себестоимость = сырьё / выход_ТТК × (1 + потери% / 100)

Маржинальность (доля прибыли в цене):
    маржа% = (оптовая_цена − себестоимость) / оптовая_цена × 100
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.models import UNIT_FACTOR, Product, TechCard

_CENT = Decimal("0.01")


def line_cost(quantity: Decimal, unit: str, price_per_unit: Decimal) -> Decimal:
    """Стоимость одной строки рецепта (без округления — округляем только итог)."""
    return Decimal(quantity) / UNIT_FACTOR[unit] * Decimal(price_per_unit)


def unit_cost(tech_card: TechCard | None) -> Decimal:
    """Себестоимость одного изделия, сом (округление до тыйына)."""
    if tech_card is None or not tech_card.items:
        return Decimal("0.00")
    raw = sum(
        (line_cost(i.quantity, i.ingredient.unit, i.ingredient.price_per_unit) for i in tech_card.items),
        Decimal("0"),
    )
    per_item = raw / tech_card.output_qty
    with_waste = per_item * (1 + Decimal(tech_card.waste_percent) / 100)
    return with_waste.quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass
class Margin:
    cost: Decimal          # себестоимость 1 шт
    profit: Decimal        # прибыль с 1 шт
    margin_percent: Decimal


def product_margin(product: Product) -> Margin:
    """Себестоимость, прибыль и маржинальность изделия."""
    cost = unit_cost(product.tech_card)
    price = Decimal(product.wholesale_price)
    profit = (price - cost).quantize(_CENT)
    percent = (profit / price * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if price else Decimal("0")
    return Margin(cost=cost, profit=profit, margin_percent=percent)
