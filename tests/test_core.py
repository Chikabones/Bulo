"""Модульные тесты бизнес-логики: дедлайн, себестоимость, безопасность, форматирование."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select

from app.config import settings
from app.core import deadline
from app.core.formatting import money, phone
from app.core.security import generate_login, generate_password, hash_password, verify_password
from app.models import Product
from app.services.costing_service import line_cost, product_margin, unit_cost

TZ = settings.tz


# ----------------------------- Дедлайн -----------------------------

def test_deadline_is_22_00_bishkek_on_previous_day():
    dl = deadline.deadline_for(date(2026, 11, 28))
    assert dl == datetime(2026, 11, 27, 22, 0, tzinfo=TZ)
    assert dl.utcoffset().total_seconds() == 6 * 3600  # Бишкек = UTC+6


def test_order_open_before_deadline_and_closed_after():
    target = date(2026, 11, 28)
    assert deadline.is_order_open(target, datetime(2026, 11, 27, 21, 59, tzinfo=TZ))
    assert not deadline.is_order_open(target, datetime(2026, 11, 27, 22, 0, tzinfo=TZ))


def test_nearest_open_date_switches_to_day_after_tomorrow():
    assert deadline.nearest_open_date(datetime(2026, 11, 27, 18, 0, tzinfo=TZ)) == date(2026, 11, 28)
    assert deadline.nearest_open_date(datetime(2026, 11, 27, 22, 30, tzinfo=TZ)) == date(2026, 11, 29)


def test_seconds_left():
    now = datetime(2026, 11, 27, 21, 0, tzinfo=TZ)
    assert deadline.seconds_left(date(2026, 11, 28), now) == 3600
    assert deadline.seconds_left(date(2026, 11, 27), now) == 0


# ----------------------------- Себестоимость -----------------------------

def test_line_cost_converts_grams_and_ml():
    assert line_cost(Decimal(85), "kg", Decimal(55)) == Decimal("4.675")     # 85 г муки × 55 сом/кг
    assert line_cost(Decimal(35), "l", Decimal(85)) == Decimal("2.975")      # 35 мл молока × 85 сом/л
    assert line_cost(Decimal("0.3"), "pcs", Decimal(13)) == Decimal("3.9")   # 0,3 яйца × 13 сом


def test_cinnabon_cost_matches_manual_calculation(db):
    p = db.scalar(select(Product).where(Product.name == "Синнабон классический"))
    # Сырьё: 4.675 + 21.25 + 5.4 + 6 + 38 + 2.975 + 3.9 + 1.8 = 84.00; потери 3% → 86.52
    assert unit_cost(p.tech_card) == Decimal("86.52")
    m = product_margin(p)
    assert m.profit == Decimal("63.48")
    assert m.margin_percent == Decimal("42.3")


def test_batch_tech_card_divides_by_output(db):
    """ТТК круассана рассчитана на 10 шт — себестоимость делится на выход."""
    p = db.scalar(select(Product).where(Product.name == "Круассан классический"))
    assert p.tech_card.output_qty == 10
    # (22 + 212.5 + 3.825 + 15.3 + 26 + 9) / 10 × 1.05 = 30.31
    assert unit_cost(p.tech_card) == Decimal("30.31")


# ----------------------------- Безопасность -----------------------------

def test_password_hash_roundtrip():
    h = hash_password("секрет-123")
    assert h != "секрет-123" and h.startswith("$2b$")
    assert verify_password("секрет-123", h)
    assert not verify_password("неверный", h)
    assert not verify_password("x", "битый-хэш")


def test_generated_password_is_strong():
    for _ in range(20):
        pwd = generate_password()
        assert len(pwd) == 10
        assert any(c.isdigit() for c in pwd) and any(c.islower() for c in pwd) and any(c.isupper() for c in pwd)
        assert not set(pwd) & set("0O1lI")


def test_generate_login_transliterates():
    assert generate_login("Кофейня «Самал»") == "samal"
    assert generate_login("Brew & Bake Асанбай") == "brew_bake_asanbay"


# ----------------------------- Форматирование -----------------------------

def test_money_format_in_som():
    assert money(12450) == "12 450 сом"
    assert money(Decimal("150.00")) == "150 сом"


def test_phone_format_kg():
    assert phone("+996555123450") == "+996 555 123 450"
