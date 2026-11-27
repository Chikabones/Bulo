"""«Мои заявки», карточка заказа, PDF-накладная, сумма прописью."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.deadline import now_local
from app.core.num2words_ru import amount_in_words, plural
from app.models import Branch, Network, Order

TODAY = now_local().date()


@pytest.mark.parametrize("value, expected", [
    ("10975", "Десять тысяч девятьсот семьдесят пять сомов 00 тыйынов"),
    ("1", "Один сом 00 тыйынов"),
    ("21.01", "Двадцать один сом 01 тыйын"),
    ("2002.50", "Две тысячи два сома 50 тыйынов"),
    ("1000000", "Один миллион сомов 00 тыйынов"),
    ("0.03", "Ноль сомов 03 тыйына"),
])
def test_amount_in_words(value, expected):
    assert amount_in_words(Decimal(value)) == expected


def test_plural():
    f = ("сом", "сома", "сомов")
    assert [plural(n, f) for n in (1, 2, 5, 11, 21, 22, 111)] == ["сом", "сома", "сомов", "сомов", "сом", "сома", "сомов"]


def _chui_orders(db):
    b = db.scalar(select(Branch).join(Network).where(Network.name == "Zebra Coffee", Branch.name == "Чуй"))
    return db.scalars(select(Order).where(Order.branch_id == b.id)).all()


def test_history_filters(staff_client, db):
    data = staff_client.get("/api/app/orders?per_page=100").json()
    assert data["total"] == len(_chui_orders(db))
    dates = [o["delivery_date"] for o in data["items"]]
    assert dates == sorted(dates, reverse=True)
    d = staff_client.get("/api/app/orders?status=delivered&per_page=100").json()
    assert d["items"] and all(o["status"] == "delivered" for o in d["items"])
    frm, to = TODAY - timedelta(days=3), TODAY - timedelta(days=1)
    d = staff_client.get(f"/api/app/orders?date_from={frm}&date_to={to}").json()
    assert all(frm.isoformat() <= o["delivery_date"] <= to.isoformat() for o in d["items"])


def test_history_validation(staff_client):
    assert staff_client.get(f"/api/app/orders?date_from={TODAY}&date_to={TODAY - timedelta(days=5)}").status_code == 422
    assert staff_client.get("/api/app/orders?status=unknown").status_code == 422


def test_order_detail_and_invoice(staff_client, db):
    o = _chui_orders(db)[0]
    r = staff_client.get(f"/app/orders/{o.id}")
    assert r.status_code == 200 and o.number in r.text and "История статусов" in r.text
    pdf = staff_client.get(f"/app/orders/{o.id}/invoice.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and b"/FontFile2" in pdf.content


def test_manager_sees_network_order_detail(manager_client, db):
    o = _chui_orders(db)[0]
    assert manager_client.get(f"/app/orders/{o.id}").status_code == 200
    assert manager_client.get(f"/app/orders/{o.id}/invoice.pdf").status_code == 200


def test_foreign_order_is_404(staff_client, nero_client, db):
    foreign = db.scalar(select(Order).join(Branch).join(Network).where(Network.name == "Неро"))
    assert staff_client.get(f"/app/orders/{foreign.id}").status_code == 404
    assert staff_client.get(f"/app/orders/{foreign.id}/invoice.pdf").status_code == 404
    chui = _chui_orders(db)[0]
    assert nero_client.get(f"/app/orders/{chui.id}").status_code == 404


def test_profile_without_statistics(staff_client):
    html = staff_client.get("/app/profile").text
    assert "Чуй" in html and "пр. Чуй, 147" in html and "zebra_chui" in html
    assert "Средний чек" not in html and "Любимая позиция" not in html
