"""Тесты этапа 3: история заказов, карточка заказа, профиль, PDF-накладная, сумма прописью."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.deadline import now_local
from app.core.num2words_ru import amount_in_words, plural
from app.models import Order, Partner

TODAY = now_local().date()


# ----------------------------- Сумма прописью -----------------------------

@pytest.mark.parametrize("value, expected", [
    ("10975", "Десять тысяч девятьсот семьдесят пять сомов 00 тыйынов"),
    ("1", "Один сом 00 тыйынов"),
    ("21.01", "Двадцать один сом 01 тыйын"),
    ("2002.50", "Две тысячи два сома 50 тыйынов"),
    ("111000", "Сто одиннадцать тысяч сомов 00 тыйынов"),
    ("1000000", "Один миллион сомов 00 тыйынов"),
    ("0.03", "Ноль сомов 03 тыйына"),
])
def test_amount_in_words(value, expected):
    assert amount_in_words(Decimal(value)) == expected


def test_plural_teens():
    forms = ("сом", "сома", "сомов")
    assert [plural(n, forms) for n in (1, 2, 5, 11, 14, 21, 22, 25, 111)] == \
           ["сом", "сома", "сомов", "сомов", "сомов", "сом", "сома", "сомов", "сомов"]


# ----------------------------- История -----------------------------

def _archa_orders(db):
    p = db.scalar(select(Partner).where(Partner.name == "Арча Coffee"))
    return db.scalars(select(Order).where(Order.partner_id == p.id)).all()


def test_history_returns_only_own_orders(partner_client, db):
    data = partner_client.get("/api/partner/orders?per_page=100").json()
    own_ids = {o.id for o in _archa_orders(db)}
    assert data["total"] == len(own_ids)
    assert {o["id"] for o in data["items"]} == own_ids


def test_history_sorted_newest_first(partner_client):
    items = partner_client.get("/api/partner/orders?per_page=100").json()["items"]
    dates = [o["delivery_date"] for o in items]
    assert dates == sorted(dates, reverse=True)


def test_history_filter_by_status_and_summary(partner_client, db):
    data = partner_client.get("/api/partner/orders?status=delivered&per_page=100").json()
    assert data["items"] and all(o["status"] == "delivered" for o in data["items"])
    expected = sum(o.total_amount for o in _archa_orders(db) if o.status == "delivered")
    assert Decimal(str(data["summary"]["amount"])) == expected


def test_history_filter_by_dates(partner_client):
    frm, to = TODAY - timedelta(days=3), TODAY - timedelta(days=1)
    data = partner_client.get(f"/api/partner/orders?date_from={frm}&date_to={to}&per_page=100").json()
    assert all(frm.isoformat() <= o["delivery_date"] <= to.isoformat() for o in data["items"])


def test_history_summary_excludes_cancelled(partner_client, db):
    data = partner_client.get("/api/partner/orders?per_page=100").json()
    expected = sum(o.total_amount for o in _archa_orders(db) if o.status != "cancelled")
    assert Decimal(str(data["summary"]["amount"])) == expected


def test_history_pagination(partner_client):
    first = partner_client.get("/api/partner/orders?per_page=3&page=1").json()
    second = partner_client.get("/api/partner/orders?per_page=3&page=2").json()
    assert len(first["items"]) == 3 and first["pages"] >= 2
    assert not {o["id"] for o in first["items"]} & {o["id"] for o in second["items"]}


def test_history_validation(partner_client):
    r = partner_client.get(f"/api/partner/orders?date_from={TODAY}&date_to={TODAY - timedelta(days=5)}")
    assert r.status_code == 422
    assert partner_client.get("/api/partner/orders?status=unknown").status_code == 422


# ----------------------------- Страницы -----------------------------

def test_orders_page_renders(partner_client):
    r = partner_client.get("/partner/orders")
    assert r.status_code == 200 and "orderHistory" in r.text


def test_order_detail_page(partner_client, db):
    order = _archa_orders(db)[0]
    r = partner_client.get(f"/partner/orders/{order.id}")
    assert r.status_code == 200
    assert order.number in r.text and "История статусов" in r.text and "invoice.pdf" in r.text


def test_foreign_order_detail_is_404(partner_client, db):
    foreign = db.scalar(select(Order).join(Partner).where(Partner.name != "Арча Coffee"))
    assert partner_client.get(f"/partner/orders/{foreign.id}").status_code == 404
    assert partner_client.get(f"/partner/orders/{foreign.id}/invoice.pdf").status_code == 404


def test_profile_page(partner_client):
    r = partner_client.get("/partner/profile")
    assert r.status_code == 200
    for text in ("Арча Coffee", "пр. Чуй, 147", "+996 555 123 450", "Аккаунт активен", "Средний чек"):
        assert text in r.text


# ----------------------------- PDF -----------------------------

def test_invoice_pdf_download(partner_client, db):
    order = _archa_orders(db)[0]
    r = partner_client.get(f"/partner/orders/{order.id}/invoice.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert "attachment" in r.headers["content-disposition"] and order.number in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF") and len(r.content) > 5000


def test_invoice_pdf_contains_cyrillic_font(partner_client, db):
    """Шрифт с кириллицей встроен в документ (иначе вместо букв будут квадраты)."""
    order = _archa_orders(db)[0]
    content = partner_client.get(f"/partner/orders/{order.id}/invoice.pdf").content
    assert b"/FontFile2" in content  # встроенный TrueType-шрифт


def test_invoice_requires_login(client):
    r = client.get("/partner/orders/1/invoice.pdf")
    assert r.status_code == 303 and r.headers["location"] == "/login"
