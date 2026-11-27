"""
Заказы филиалов: каталог, даты (кнопки + календарь), дедлайн, создание, обновление,
отмена, повтор, и главное — область видимости филиалов.

Время «замораживается» подменой app.core.deadline.now_local.
"""
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select

import seed
from app.config import settings
from app.core import deadline
from app.models import Branch, Network, Order, OrderStatus, Product
from tests.conftest import login

TODAY = deadline.now_local().date()


def at(hh: int, mm: int = 0) -> datetime:
    return datetime.combine(TODAY, time(hh, mm), tzinfo=settings.tz)


@pytest.fixture
def freeze(monkeypatch):
    def _set(moment: datetime):
        monkeypatch.setattr(deadline, "now_local", lambda: moment)
    _set(at(18))
    return _set


@pytest.fixture
def samal():
    """Бариста одиночной кофейни «Самал» — в seed у неё нет заказа на завтра."""
    c = login("samal", seed.staff_password("samal"))
    yield c
    c.close()


@pytest.fixture
def products(db):
    return {p.name: p for p in db.scalars(select(Product))}


def branch(db, network: str, name: str) -> Branch:
    return db.scalar(select(Branch).join(Network).where(Network.name == network, Branch.name == name))


def body(products, day, *items, comment=None, branch_id=None):
    b = {"delivery_date": day.isoformat(), "comment": comment,
         "items": [{"product_id": products[n].id, "quantity": q} for n, q in items]}
    if branch_id:
        b["branch_id"] = branch_id
    return b


# ----------------------------- Каталог и даты -----------------------------

def test_catalog(staff_client):
    data = staff_client.get("/api/app/catalog").json()
    assert len(data["products"]) >= 8 and "Синнабон классический" in {p["name"] for p in data["products"]}
    assert {c["name"] for c in data["categories"]} == {"Синнабоны", "Круассаны", "Слойки", "Тарты", "Сезонное"}


def test_context_for_staff_and_manager(staff_client, manager_client):
    s = staff_client.get("/api/app/context").json()
    assert [b["name"] for b in s["branches"]] == ["Чуй"] and s["is_manager"] is False
    m = manager_client.get("/api/app/context").json()
    assert m["is_manager"] is True and m["network"]["name"] == "Zebra Coffee"
    assert {"Чуй", "ЦУМ", "Ахунбаева", "Асанбай"} <= {b["name"] for b in m["branches"]}
    assert len(m["reasons"]) == 5


def test_dates_default_tomorrow(freeze, staff_client):
    dates = staff_client.get("/api/app/delivery-dates").json()["dates"]
    assert len(dates) == 7 and dates[0]["label"] == "Завтра" and dates[0]["open"] is True
    assert dates[0]["seconds_left"] == 4 * 3600


def test_calendar_any_future_date(freeze, staff_client):
    far = TODAY + timedelta(days=30)
    data = staff_client.get(f"/api/app/delivery-dates?extra={far}").json()
    assert data["horizon_days"] == 60
    assert far.isoformat() in [d["date"] for d in data["dates"]]
    too_far = TODAY + timedelta(days=90)
    assert too_far.isoformat() not in [d["date"] for d in
                                       staff_client.get(f"/api/app/delivery-dates?extra={too_far}").json()["dates"]]


def test_after_deadline_tomorrow_closed(freeze, staff_client):
    freeze(at(22, 30))
    dates = staff_client.get("/api/app/delivery-dates").json()["dates"]
    assert dates[0]["open"] is False and dates[1]["open"] is True


# ----------------------------- Создание и правила -----------------------------

def test_create_order_for_own_branch(freeze, samal, products, db):
    day = TODAY + timedelta(days=2)
    r = samal.post("/api/app/orders", json=body(products, day, ("Синнабон классический", 12),
                                                 ("Круассан классический", 15), comment="  До 07:30  "))
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["branch"] == "Кофейня «Самал»" and o["total_items"] == 27 and o["comment"] == "До 07:30"
    assert "unit_cost" not in str(o)                     # себестоимость кофейне не отдаём
    assert db.get(Order, o["id"]).branch.name == "Кофейня «Самал»"


def test_order_far_ahead_via_calendar(freeze, samal, products):
    r = samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=40), ("Тарт шоколадный", 4)))
    assert r.status_code == 201
    r = samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=70), ("Тарт шоколадный", 4)))
    assert r.status_code == 400 and "60 дней" in r.json()["detail"]


def test_one_order_per_branch_per_day(freeze, samal, products):
    day = TODAY + timedelta(days=2)
    r = samal.post("/api/app/orders", json=body(products, day, ("Тарт шоколадный", 4)))
    assert r.status_code == 409 and "уже есть заказ" in r.json()["detail"]


@pytest.mark.parametrize("item, message", [
    (("Круассан классический", 12), "кратно 5"),
    (("Круассан классический", 5), "минимальная партия"),
])
def test_quantity_rules(freeze, samal, products, item, message):
    r = samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=3), item))
    assert r.status_code == 400 and message in r.json()["detail"]


def test_deadline_blocks_tomorrow(freeze, samal, products):
    freeze(at(22, 1))
    r = samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=1), ("Тарт шоколадный", 4)))
    assert r.status_code == 409 and "закрыт в 22:00" in r.json()["detail"]


# ----------------------------- Обновление, отмена, повтор -----------------------------

def test_update_and_cancel(freeze, samal, products):
    o = samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=5), ("Тарт шоколадный", 4))).json()
    upd = {"comment": "Позвонить", "items": [{"product_id": products["Тарт шоколадный"].id, "quantity": 6},
                                             {"product_id": products["Слойка с вишней"].id, "quantity": 10}]}
    r = samal.put(f"/api/app/orders/{o['id']}", json=upd)
    assert r.status_code == 200 and r.json()["total_items"] == 16
    assert samal.post(f"/api/app/orders/{o['id']}/cancel", json={}).json()["status"] == "cancelled"
    # дата освободилась
    assert samal.post("/api/app/orders", json=body(products, TODAY + timedelta(days=5), ("Тарт шоколадный", 4))).status_code == 201


def test_cannot_edit_in_production(freeze, staff_client, db):
    o = db.scalar(select(Order).where(Order.delivery_date == TODAY + timedelta(days=1),
                                      Order.branch_id == branch(db, "Zebra Coffee", "Чуй").id))
    o.status = OrderStatus.IN_PRODUCTION
    db.commit()
    try:
        r = staff_client.post(f"/api/app/orders/{o.id}/cancel", json={})
        assert r.status_code == 409 and "Готовится" in r.json()["detail"]
    finally:
        o.status = OrderStatus.ACCEPTED
        db.commit()


def test_repeat_last(staff_client):
    assert staff_client.get("/api/app/orders/last").json()["items"]


# ----------------------------- Область видимости -----------------------------

def test_staff_cannot_use_other_branch(freeze, staff_client, products, db):
    other = branch(db, "Zebra Coffee", "ЦУМ")
    r = staff_client.post("/api/app/orders", json=body(products, TODAY + timedelta(days=6), ("Тарт шоколадный", 4),
                                                       branch_id=other.id))
    assert r.status_code == 404
    assert staff_client.get(f"/api/app/delivery-dates?branch_id={other.id}").status_code == 404
    foreign = db.scalar(select(Order).where(Order.branch_id == other.id))
    assert staff_client.get(f"/api/app/orders/{foreign.id}").status_code == 404


def test_manager_orders_for_any_own_branch(freeze, manager_client, products, db):
    tsum = branch(db, "Zebra Coffee", "ЦУМ")
    r = manager_client.post("/api/app/orders", json=body(products, TODAY + timedelta(days=7), ("Тарт шоколадный", 4),
                                                         branch_id=tsum.id))
    assert r.status_code == 201 and r.json()["branch"] == "Zebra Coffee · ЦУМ"
    # но не для чужой сети
    nero = branch(db, "Неро", "Киевская")
    r = manager_client.post("/api/app/orders", json=body(products, TODAY + timedelta(days=7), ("Тарт шоколадный", 4),
                                                         branch_id=nero.id))
    assert r.status_code == 404
    foreign = db.scalar(select(Order).where(Order.branch_id == nero.id))
    assert manager_client.get(f"/api/app/orders/{foreign.id}").status_code == 404
    assert manager_client.post(f"/api/app/orders/{foreign.id}/cancel", json={}).status_code == 404


def test_manager_history_all_branches(manager_client, db):
    data = manager_client.get("/api/app/orders?per_page=100").json()
    names = {o["branch"] for o in data["items"]}
    assert len(names) >= 3 and all(n.startswith("Zebra Coffee") for n in names)
    assert "summary" not in data                       # без статистики


def test_staff_history_only_own(staff_client):
    data = staff_client.get("/api/app/orders?per_page=100").json()
    assert {o["branch"] for o in data["items"]} == {"Zebra Coffee · Чуй"}


def test_disabled_branch_cannot_order(freeze, manager_client, director_client, products, db):
    b = branch(db, "Zebra Coffee", "Ахунбаева")
    director_client.patch(f"/api/admin/branches/{b.id}/active", json={"is_active": False})
    try:
        r = manager_client.post("/api/app/orders", json=body(products, TODAY + timedelta(days=8),
                                                             ("Тарт шоколадный", 4), branch_id=b.id))
        assert r.status_code == 409 and "отключён" in r.json()["detail"]
    finally:
        director_client.patch(f"/api/admin/branches/{b.id}/active", json={"is_active": True})
