"""
Тесты оформления ночного заказа (этап 2): каталог, даты, дедлайн, создание,
изменение, отмена, повтор прошлого заказа и разграничение доступа.

Время «замораживается» подменой app.core.deadline.now_local, поэтому
тесты не зависят от того, в котором часу их запускают.
"""
from datetime import datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.core import deadline
from app.main import app
from app.models import Order, OrderStatus, Product

TODAY = deadline.now_local().date()


def at(hh: int, mm: int = 0) -> datetime:
    """Сегодняшний момент по Бишкеку."""
    return datetime.combine(TODAY, time(hh, mm), tzinfo=settings.tz)


@pytest.fixture
def freeze(monkeypatch):
    """Позволяет установить «текущее время» по Бишкеку."""
    def _set(moment: datetime):
        monkeypatch.setattr(deadline, "now_local", lambda: moment)
    _set(at(18))  # по умолчанию 18:00 — приём на завтра открыт
    return _set


@pytest.fixture
def samal():
    """Кофейня «Самал» — в seed у неё нет заказа на завтра."""
    with TestClient(app, follow_redirects=False) as c:
        assert c.post("/api/auth/login", json={"login": "samal", "password": "samal2026"}).status_code == 200
        yield c


@pytest.fixture
def products(db):
    return {p.name: p for p in db.scalars(select(Product))}


def body(products, date, *items, comment=None):
    return {
        "delivery_date": date.isoformat(),
        "comment": comment,
        "items": [{"product_id": products[name].id, "quantity": q} for name, q in items],
    }


# ----------------------------- Каталог и даты -----------------------------

def test_catalog_lists_available_products(partner_client):
    data = partner_client.get("/api/partner/catalog").json()
    assert len(data["products"]) == 8
    assert {c["name"] for c in data["categories"]} == {"Синнабоны", "Круассаны", "Слойки", "Тарты", "Сезонное"}
    p = next(p for p in data["products"] if p["name"] == "Круассан классический")
    assert p["order_step"] == 5 and p["min_qty"] == 10 and p["price"] == 95


def test_catalog_hides_stop_list(partner_client, db, products):
    tart = db.get(Product, products["Тарт шоколадный"].id)
    tart.is_available = False
    db.commit()
    try:
        names = {p["name"] for p in partner_client.get("/api/partner/catalog").json()["products"]}
        assert "Тарт шоколадный" not in names
    finally:
        tart.is_available = True
        db.commit()


def test_delivery_dates_before_deadline(freeze, partner_client):
    dates = partner_client.get("/api/partner/delivery-dates").json()["dates"]
    assert len(dates) == 7
    tomorrow = dates[0]
    assert tomorrow["label"] == "Завтра" and tomorrow["open"] is True
    assert tomorrow["seconds_left"] == 4 * 3600  # 18:00 → 22:00
    assert tomorrow["order"]["editable"] is True  # у «Арчи» уже есть заказ на завтра


def test_delivery_dates_after_deadline(freeze, partner_client):
    freeze(at(22, 30))
    dates = partner_client.get("/api/partner/delivery-dates").json()["dates"]
    assert dates[0]["open"] is False and dates[0]["seconds_left"] == 0
    assert dates[0]["order"]["editable"] is False
    assert dates[1]["open"] is True  # послезавтра — можно


# ----------------------------- Создание -----------------------------

def test_create_order(freeze, samal, products, db):
    day = TODAY + timedelta(days=2)
    r = samal.post("/api/partner/orders", json=body(
        products, day, ("Синнабон классический", 12), ("Круассан классический", 15),
        comment="  Привезти до 07:30, вход со двора  "))
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["number"] == f"BULO-{day:%y%m%d}-0001"
    assert o["status"] == "accepted" and o["editable"] is True
    assert o["total_items"] == 27
    assert o["total_amount"] == 12 * 150 + 15 * 95
    assert o["comment"] == "Привезти до 07:30, вход со двора"

    order = db.get(Order, o["id"])
    assert order.history[0].to_status == OrderStatus.ACCEPTED
    assert all(i.unit_cost > 0 for i in order.items)  # снимок себестоимости сохранён


def test_second_order_same_date_rejected(freeze, samal, products):
    day = TODAY + timedelta(days=2)  # заказ создан предыдущим тестом
    r = samal.post("/api/partner/orders", json=body(products, day, ("Тарт шоколадный", 4)))
    assert r.status_code == 409
    assert "уже есть заказ" in r.json()["detail"]


@pytest.mark.parametrize("item, message", [
    (("Круассан классический", 12), "кратно 5"),
    (("Круассан классический", 5), "минимальная партия"),
    (("Синнабон классический", 2), "минимальная партия"),
])
def test_quantity_rules(freeze, samal, products, item, message):
    r = samal.post("/api/partner/orders", json=body(products, TODAY + timedelta(days=3), item))
    assert r.status_code == 400
    assert message in r.json()["detail"]


def test_stop_list_product_rejected(freeze, samal, products, db):
    p = db.get(Product, products["Слойка с вишней"].id)
    p.is_available = False
    db.commit()
    try:
        r = samal.post("/api/partner/orders", json=body(products, TODAY + timedelta(days=3), ("Слойка с вишней", 5)))
        assert r.status_code == 400 and "стоп-листе" in r.json()["detail"]
    finally:
        p.is_available = True
        db.commit()


def test_empty_and_duplicate_items_rejected(freeze, samal, products):
    day = TODAY + timedelta(days=3)
    assert samal.post("/api/partner/orders", json=body(products, day)).status_code == 422
    dup = body(products, day, ("Тарт шоколадный", 4), ("Тарт шоколадный", 6))
    assert samal.post("/api/partner/orders", json=dup).status_code == 422


def test_cannot_order_for_today_or_past(freeze, samal, products):
    r = samal.post("/api/partner/orders", json=body(products, TODAY, ("Тарт шоколадный", 4)))
    assert r.status_code == 400


def test_tomorrow_blocked_after_deadline_but_day_after_open(freeze, samal, products):
    freeze(at(22, 1))
    r = samal.post("/api/partner/orders", json=body(products, TODAY + timedelta(days=1), ("Тарт шоколадный", 4)))
    assert r.status_code == 409
    assert "закрыт в 22:00" in r.json()["detail"]
    r = samal.post("/api/partner/orders", json=body(products, TODAY + timedelta(days=4), ("Тарт шоколадный", 4)))
    assert r.status_code == 201


# ----------------------------- Изменение и отмена -----------------------------

def _create(client, products, day, *items):
    r = client.post("/api/partner/orders", json=body(products, day, *items))
    assert r.status_code == 201, r.text
    return r.json()


def test_update_order_replaces_items(freeze, samal, products):
    o = _create(samal, products, TODAY + timedelta(days=5), ("Синнабон классический", 8), ("Тарт шоколадный", 4))
    upd = {"comment": "Курьеру позвонить", "items": [
        {"product_id": products["Синнабон классический"].id, "quantity": 20},  # та же позиция — новое кол-во
        {"product_id": products["Слойка с вишней"].id, "quantity": 10},
    ]}
    r = samal.put(f"/api/partner/orders/{o['id']}", json=upd)
    assert r.status_code == 200, r.text
    data = r.json()
    assert {i["name"]: i["quantity"] for i in data["items"]} == {"Синнабон классический": 20, "Слойка с вишней": 10}
    assert data["total_amount"] == 20 * 150 + 10 * 90
    assert data["comment"] == "Курьеру позвонить"


def test_cancel_then_reorder_same_date(freeze, samal, products):
    day = TODAY + timedelta(days=6)
    o = _create(samal, products, day, ("Тарт шоколадный", 4))
    r = samal.post(f"/api/partner/orders/{o['id']}/cancel", json={})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    # После отмены дата освобождается для нового заказа
    o2 = _create(samal, products, day, ("Тарт шоколадный", 6))
    assert o2["number"].endswith("-0002")
    # Отменённый заказ повторно отменить / изменить нельзя
    assert samal.post(f"/api/partner/orders/{o['id']}/cancel", json={}).status_code == 409


def test_edit_blocked_after_deadline(freeze, partner_client, products, db):
    """У «Арчи» есть заказ на завтра; после 22:00 его нельзя изменить."""
    order = db.scalar(select(Order).where(Order.delivery_date == TODAY + timedelta(days=1),
                                          Order.partner.has(name="Арча Coffee")))
    freeze(at(22, 5))
    upd = {"items": [{"product_id": products["Тарт шоколадный"].id, "quantity": 4}]}
    r = partner_client.put(f"/api/partner/orders/{order.id}", json=upd)
    assert r.status_code == 409 and "Дедлайн" in r.json()["detail"]
    assert partner_client.post(f"/api/partner/orders/{order.id}/cancel", json={}).status_code == 409


def test_edit_blocked_when_in_production(freeze, partner_client, db):
    order = db.scalar(select(Order).where(Order.delivery_date == TODAY + timedelta(days=1),
                                          Order.partner.has(name="Арча Coffee")))
    order.status = OrderStatus.IN_PRODUCTION
    db.commit()
    try:
        r = partner_client.post(f"/api/partner/orders/{order.id}/cancel", json={})
        assert r.status_code == 409 and "В цехе" in r.json()["detail"]
    finally:
        order.status = OrderStatus.ACCEPTED
        db.commit()


# ----------------------------- Повтор и доступ -----------------------------

def test_repeat_last_order(partner_client):
    r = partner_client.get("/api/partner/orders/last")
    assert r.status_code == 200
    data = r.json()
    assert data["items"] and all("available" in i for i in data["items"])


def test_cannot_see_other_partner_order(freeze, samal, db):
    foreign = db.scalar(select(Order).where(Order.partner.has(name="Арча Coffee")))
    assert samal.get(f"/api/partner/orders/{foreign.id}").status_code == 404
    assert samal.post(f"/api/partner/orders/{foreign.id}/cancel", json={}).status_code == 404


def test_admin_has_no_access_to_partner_api(admin_client):
    assert admin_client.get("/api/partner/catalog").status_code == 403


def test_anonymous_gets_401_json(client):
    r = client.get("/api/partner/catalog")
    assert r.status_code == 401 and r.json()["detail"] == "Требуется вход в систему"


def test_catalog_page_renders(partner_client):
    r = partner_client.get("/partner/catalog?repeat=1")
    assert r.status_code == 200 and "orderBuilder" in r.text
