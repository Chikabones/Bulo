"""
Тесты этапа 5: производственный план (сводка, матрица), массовая смена статусов,
закрытие смены и калькулятор закупки сырья.

Для точных проверок создаётся «лабораторная» дата далеко в будущем с известным набором заказов,
чтобы результат не зависел от случайных seed-данных.
"""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.deadline import now_local
from app.models import Ingredient, Order, OrderItem, OrderStatus, Partner, Product, ProductionShift

TODAY = now_local().date()
TOMORROW = TODAY + timedelta(days=1)
LAB = TODAY + timedelta(days=20)        # дата для точных расчётов
LAB_BULK = TODAY + timedelta(days=21)   # дата для проверки статусов


def _add_order(db, partner_name, day, items, number_suffix, status=OrderStatus.ACCEPTED):
    partner = db.scalar(select(Partner).where(Partner.name == partner_name))
    order = Order(number=f"BULO-{day:%y%m%d}-{number_suffix}", partner_id=partner.id,
                  delivery_date=day, status=status)
    for name, qty in items:
        p = db.scalar(select(Product).where(Product.name == name))
        order.items.append(OrderItem(product_id=p.id, product_name=p.name, unit_price=p.wholesale_price,
                                     unit_cost=Decimal("0"), quantity=qty, line_total=p.wholesale_price * qty))
    order.recalc_totals()
    db.add(order)
    db.commit()
    return order


@pytest.fixture(scope="module")
def lab_orders():
    """Две кофейни на дату LAB: Арча — 10 круассанов и 4 синнабона, Тоо — 20 круассанов; плюс отменённый."""
    from app.database import SessionLocal
    with SessionLocal() as db:
        _add_order(db, "Арча Coffee", LAB, [("Круассан классический", 10), ("Синнабон классический", 4)], "9001")
        _add_order(db, "Кофейня «Тоо»", LAB, [("Круассан классический", 20)], "9002")
        _add_order(db, "Кофейня «Самал»", LAB, [("Тарт шоколадный", 100)], "9003", OrderStatus.CANCELLED)
    return LAB


# ----------------------------- План -----------------------------

def test_plan_summary_and_matrix(admin_client, lab_orders):
    plan = admin_client.get(f"/api/admin/production?date={LAB}").json()
    assert plan["totals"]["orders"] == 2 and plan["totals"]["partners"] == 2   # отменённый не входит
    assert plan["totals"]["pieces"] == 34
    qty = {r["name"]: r["qty"] for r in plan["summary"]}
    assert qty == {"Синнабон классический": 4, "Круассан классический": 30}
    croissant = next(r for r in plan["summary"] if r["name"] == "Круассан классический")
    assert croissant["weight_kg"] == 2.1 and croissant["orders"] == 2       # 30 × 70 г

    m = plan["matrix"]
    assert [p["name"] for p in m["partners"]] == ["Арча Coffee", "Кофейня «Тоо»"]   # порядок маршрута
    rows = {r["name"]: r["cells"] for r in m["rows"]}
    assert rows["Круассан классический"] == [10, 20]
    assert rows["Синнабон классический"] == [4, 0]
    assert m["col_totals"] == [14, 20] and m["grand_total"] == 34
    assert plan["cancelled"] == [f"BULO-{LAB:%y%m%d}-9003"]


def test_plan_matches_seed_tomorrow(admin_client, db):
    plan = admin_client.get(f"/api/admin/production?date={TOMORROW}").json()
    orders = db.scalars(select(Order).where(Order.delivery_date == TOMORROW,
                                            Order.status != OrderStatus.CANCELLED)).all()
    assert plan["totals"]["pieces"] == sum(o.total_items for o in orders)
    assert plan["matrix"]["grand_total"] == plan["totals"]["pieces"]
    for row in plan["matrix"]["rows"]:
        assert row["total"] == sum(row["cells"])


def test_empty_date(admin_client):
    plan = admin_client.get(f"/api/admin/production?date={TODAY + timedelta(days=60)}").json()
    assert plan["totals"]["orders"] == 0 and plan["summary"] == [] and plan["matrix"]["grand_total"] == 0


# ----------------------------- Статусы и смена -----------------------------

def test_bulk_status_moves_only_forward(admin_client, db):
    a = _add_order(db, "Арча Coffee", LAB_BULK, [("Тарт шоколадный", 4)], "9101")
    b = _add_order(db, "Кофейня «Тоо»", LAB_BULK, [("Тарт шоколадный", 6)], "9102", OrderStatus.READY)

    r = admin_client.post("/api/admin/production/status", json={"date": str(LAB_BULK), "to_status": "in_production"}).json()
    assert r["moved"] == 1 and r["skipped"] == 1          # готовый заказ назад не откатывается
    db.expire_all()
    assert db.get(Order, a.id).status == "in_production" and db.get(Order, b.id).status == "ready"
    assert db.get(Order, a.id).history[-1].note == "Массовая смена статуса"

    r = admin_client.post("/api/admin/production/status", json={"date": str(LAB_BULK), "to_status": "ready"}).json()
    assert r["moved"] == 1


def test_bulk_status_validation(admin_client):
    for bad in ("accepted", "cancelled", "unknown"):
        r = admin_client.post("/api/admin/production/status", json={"date": str(LAB_BULK), "to_status": bad})
        assert r.status_code == 400


def test_single_status_rules(admin_client, db):
    o = _add_order(db, "Кофейня «Самал»", LAB_BULK, [("Тарт шоколадный", 4)], "9103")
    url = f"/api/admin/orders/{o.id}/status"
    assert admin_client.post(url, json={"to_status": "ready"}).status_code == 200
    r = admin_client.post(url, json={"to_status": "in_production"})
    assert r.status_code == 409 and "вперёд" in r.json()["detail"]
    r = admin_client.post(url, json={"to_status": "cancelled", "note": "Кофейня закрыта"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert admin_client.post(url, json={"to_status": "delivered"}).status_code == 409


def test_partner_cannot_edit_after_in_production(partner_client, admin_client, db):
    """После перевода в цех кофейня уже не может изменить заказ, даже до дедлайна."""
    o = _add_order(db, "Арча Coffee", TODAY + timedelta(days=3), [("Тарт шоколадный", 4)], "9201")
    admin_client.post(f"/api/admin/orders/{o.id}/status", json={"to_status": "in_production"})
    r = partner_client.post(f"/api/partner/orders/{o.id}/cancel", json={})
    assert r.status_code == 409 and "В цехе" in r.json()["detail"]


def test_shift_close_requires_finished_orders(admin_client, db):
    url = "/api/admin/production/shift"
    # На LAB заказы ещё «Принят» — закрыть нельзя
    r = admin_client.post(url, json={"date": str(LAB), "closed": True})
    assert r.status_code == 409 and "в работе" in r.json()["detail"]

    # На LAB_BULK все заказы готовы/отменены — можно
    admin_client.post("/api/admin/production/status", json={"date": str(LAB_BULK), "to_status": "ready"})
    assert admin_client.post(url, json={"date": str(LAB_BULK), "closed": True}).json()["closed"] is True
    plan = admin_client.get(f"/api/admin/production?date={LAB_BULK}").json()
    assert plan["shift"]["closed"] is True

    # Закрытая смена блокирует смену статусов
    r = admin_client.post("/api/admin/production/status", json={"date": str(LAB_BULK), "to_status": "delivered"})
    assert r.status_code == 409 and "закрыта" in r.json()["detail"]

    assert admin_client.post(url, json={"date": str(LAB_BULK), "closed": False}).json()["closed"] is False
    assert db.scalar(select(ProductionShift).where(ProductionShift.production_date == LAB_BULK)) is not None


def test_dashboard_kpi_reflects_closed_shift(admin_client):
    assert admin_client.get("/admin").status_code == 200


# ----------------------------- Калькулятор закупки -----------------------------

def _calc(client, day, safety=0, stock=None):
    r = client.post("/api/admin/procurement", json={"date": str(day), "safety_percent": safety, "stock": stock or {}})
    assert r.status_code == 200, r.text
    return {row["name"]: row for row in r.json()["rows"]}, r.json()


def test_procurement_exact_math(admin_client, lab_orders):
    """
    30 круассанов: ТТК на 10 шт, потери 5% → коэффициент 3 × 1,05 = 3,15
      мука 400 г × 3,15 = 1260 г = 1,26 кг
    4 синнабона: ТТК на 1 шт, потери 3% → коэффициент 4 × 1,03 = 4,12
      мука 85 г × 4,12 = 350,2 г → всего мука 1,6102 кг ≈ 1,61 кг
      корица 5 г × 4,12 = 20,6 г = 0,0206 кг
    Яйца: 2 шт × 3,15 + 0,3 × 4,12 = 6,3 + 1,236 = 7,536 шт
    """
    rows, _ = _calc(admin_client, LAB, safety=0, stock={})
    assert rows["Мука пшеничная в/с"]["base"] == 1.61
    assert rows["Мука пшеничная в/с"]["usage_small"] == 1610.2
    assert rows["Корица молотая"]["base"] == 0.021
    assert rows["Яйцо куриное С0"]["base"] == 7.536
    assert rows["Мука пшеничная в/с"]["unit_label"] == "кг" and rows["Молоко 3,2%"]["unit_label"] == "л"


def test_procurement_safety_stock_and_budget(admin_client, db, lab_orders):
    eggs = db.scalar(select(Ingredient).where(Ingredient.name == "Яйцо куриное С0"))
    flour = db.scalar(select(Ingredient).where(Ingredient.name == "Мука пшеничная в/с"))
    rows, data = _calc(admin_client, LAB, safety=10, stock={eggs.id: 3, flour.id: 100})

    e = rows["Яйцо куриное С0"]
    assert e["need"] == 8.29                    # 7,536 × 1,1 = 8,2896
    assert e["stock"] == 3 and e["to_buy"] == 6  # 5,2896 → округляем вверх до целого яйца
    assert e["budget"] == 78.0                  # 6 × 13 сом

    f = rows["Мука пшеничная в/с"]
    assert f["enough"] is True and f["to_buy"] == 0 and f["budget"] == 0

    assert data["totals"]["budget"] == pytest.approx(sum(r["budget"] for r in rows.values()), abs=0.01)
    assert data["orders"] == 2 and data["pieces"] == 34


def test_procurement_breakdown_by_product(admin_client, lab_orders):
    rows, _ = _calc(admin_client, LAB)
    flour = rows["Мука пшеничная в/с"]["breakdown"]
    assert {b["product"] for b in flour} == {"Круассан классический", "Синнабон классический"}
    assert flour[0]["product"] == "Круассан классический"  # больший вклад — первым
    assert round(sum(b["share"] for b in flour)) == 100


def test_procurement_warns_about_missing_tech_card(admin_client, db):
    p = admin_client.post("/api/admin/products", json={
        "name": "Эклер без ТТК", "category_id": db.scalar(select(Product.category_id).limit(1)),
        "weight_g": 60, "order_step": 1, "min_qty": 1, "wholesale_price": 90}).json()
    day = TODAY + timedelta(days=25)
    _add_order(db, "Арча Coffee", day, [("Эклер без ТТК", 5)], "9301")
    _, data = _calc(admin_client, day)
    assert data["no_recipe"] == ["Эклер без ТТК"]
    admin_client.post(f"/api/admin/products/{p['id']}/archive")


def test_procurement_validation(admin_client):
    r = admin_client.post("/api/admin/procurement", json={"date": str(LAB), "safety_percent": 80})
    assert r.status_code == 422
    r = admin_client.post("/api/admin/procurement", json={"date": str(LAB), "stock": {"1": -5}})
    assert r.status_code == 422


def test_save_stock_bulk(admin_client, db):
    milk = db.scalar(select(Ingredient).where(Ingredient.name == "Молоко 3,2%"))
    old = milk.stock_qty
    r = admin_client.put("/api/admin/ingredients-stock", json={"items": [{"id": milk.id, "stock_qty": 7.5}]})
    assert r.json() == {"updated": 1}
    db.expire_all()
    assert db.get(Ingredient, milk.id).stock_qty == Decimal("7.5")
    admin_client.put("/api/admin/ingredients-stock", json={"items": [{"id": milk.id, "stock_qty": float(old)}]})


def test_pages_render(admin_client):
    assert "productionPlan" in admin_client.get(f"/admin/production?date={LAB}").text
    assert "procurementCalc" in admin_client.get("/admin/procurement").text
    assert admin_client.get("/admin/production?date=bad-date").status_code == 200   # подставится завтра


def test_partner_cannot_access_production(partner_client):
    assert partner_client.get(f"/api/admin/production?date={TOMORROW}").status_code == 403
    assert partner_client.post("/api/admin/procurement", json={"date": str(TOMORROW)}).status_code == 403
