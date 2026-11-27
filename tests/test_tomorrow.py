"""
Сценарий «заказ на завтра»: кофейня → директор / заместитель / цех.

Для изоляции от seed-данных и других тестов модуль заводит СВОЮ точку в сети Zebra Coffee
(«Завтрашняя») с отдельным бариста. Время замораживается на 18:00 сегодняшнего дня
по Бишкеку, чтобы приём заказов на завтра был открыт при любом времени прогона.
"""
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.config import settings
from app.core import deadline
from app.models import Branch, Network, Order, OrderStatus, OrderStatusHistory, Product
from app.services import tomorrow_service
from tests.conftest import CREDS, login

TODAY = deadline.now_local().date()
TOMORROW = TODAY + timedelta(days=1)
BRANCH = {"name": "Завтрашняя", "address": "г. Бишкек, ул. Ахунбаева, 200", "phone": "0700 44 55 66"}


def at(day, hh, mm=0):
    return datetime.combine(day, time(hh, mm), tzinfo=settings.tz)


@pytest.fixture(autouse=True)
def evening(monkeypatch):
    """По умолчанию сейчас 18:00 — приём заказов на завтра открыт до 22:00."""
    monkeypatch.setattr(deadline, "now_local", lambda: at(TODAY, 18))


@pytest.fixture(scope="module")
def point():
    """Своя точка Zebra Coffee + её бариста. В конце модуля точка отключается."""
    manager = login(*CREDS["manager"])
    r = manager.post("/api/app/branches", json=BRANCH)
    assert r.status_code == 201, r.text
    branch_id = r.json()["id"]
    r = manager.post("/api/app/staff", json={"full_name": "Бариста Завтрашней", "role": "branch_staff",
                                             "branch_id": branch_id})
    assert r.status_code == 201, r.text
    creds = r.json()["credentials"]
    barista = login(creds["login"], creds["password"])
    yield {"id": branch_id, "barista": barista, "manager": manager}
    manager.patch(f"/api/app/branches/{branch_id}/active", json={"is_active": False})
    barista.close()
    manager.close()


@pytest.fixture
def products(db):
    return {p.name: p for p in db.scalars(select(Product))}


def body(products, day, *items, comment=None, branch_id=None):
    b = {"delivery_date": day.isoformat(), "comment": comment,
         "items": [{"product_id": products[n].id, "quantity": q} for n, q in items]}
    if branch_id:
        b["branch_id"] = branch_id
    return b


def find_branch(data, branch_id):
    for n in data["networks"]:
        for b in n["branches"]:
            if b["branch_id"] == branch_id:
                return n, b
    return None, None


def _min(p):
    return max(p.min_qty, p.order_step)


# ----------------------------- Кофейня отправляет -----------------------------

def test_tomorrow_is_bishkek_date(monkeypatch):
    # 23:30 по Бишкеку = 17:30 UTC: «завтра» считается по Бишкеку, а не по UTC
    monkeypatch.setattr(deadline, "now_local", lambda: at(TODAY, 23, 30))
    assert tomorrow_service.tomorrow() == TOMORROW


def test_branch_sees_empty_tomorrow_then_sends(point, products):
    barista = point["barista"]
    before = barista.get("/api/app/tomorrow").json()
    assert before["date"] == TOMORROW.isoformat() and before["intake_open"] is True
    assert [b["branch_id"] for b in before["branches"]] == [point["id"]]   # бариста видит только свою точку
    assert before["branches"][0]["state"] == "waiting"

    cr = products["Круассан классический"]
    r = barista.post("/api/app/orders", json=body(products, TOMORROW, ("Круассан классический", _min(cr)),
                                                  comment="К 7:30"))
    assert r.status_code == 201, r.text
    assert r.json()["branch_id"] == point["id"]

    after = barista.get("/api/app/tomorrow").json()
    assert after["branches"][0]["state"] == "sent" and after["sent"] == 1
    assert after["branches"][0]["order"]["editable"] is True


def test_second_send_for_same_date_is_rejected_without_duplicate(point, products, db):
    cr = products["Круассан классический"]
    r = point["barista"].post("/api/app/orders", json=body(products, TOMORROW, ("Круассан классический", _min(cr))))
    assert r.status_code == 409
    n = db.query(Order).filter(Order.branch_id == point["id"], Order.delivery_date == TOMORROW,
                               Order.status != OrderStatus.CANCELLED).count()
    assert n == 1


def test_manager_sees_all_own_points_only(point):
    data = point["manager"].get("/api/app/tomorrow").json()
    names = {b["branch"] for b in data["branches"]}
    assert "Zebra Coffee · Завтрашняя" in names or any("Завтрашняя" in n for n in names)
    assert not any("Неро" in n or "Самал" in n or "Тоо" in n for n in names)
    assert "amount" not in str(data)                 # кофейням суммы по сети не отдаются


# ----------------------------- Директор / заместитель / цех -----------------------------

@pytest.mark.parametrize("who", ["director", "deputy"])
def test_management_sees_tomorrow_with_money(who, point):
    c = login(*CREDS[who])
    data = c.get("/api/admin/tomorrow").json()
    c.close()
    assert data["date"] == TOMORROW.isoformat() and data["is_tomorrow"] is True
    assert data["can"]["see_money"] is True and "delivered" in data["can"]["statuses"]
    net, b = find_branch(data, point["id"])
    assert net["network"] == "Zebra Coffee" and b["state"] == "sent"
    assert b["order"]["comment"] == "К 7:30" and b["order"]["total_amount"] > 0
    assert b["order"]["items"][0]["name"] == "Круассан классический"
    s = data["summary"]
    assert s["sent"] + s["waiting"] + s["overdue"] == s["branches_total"]
    assert s["amount"] > 0 and s["pieces"] >= b["order"]["total_items"]
    # Все сети видны: в seed минимум Zebra, Неро, Зерно и одиночные кофейни
    assert len(data["networks"]) >= 4
    assert any(e["kind"] == "created" and e["branch_id"] == point["id"] for e in data["events"])


def test_workshop_sees_tomorrow_without_money(workshop_client, point):
    data = workshop_client.get("/api/admin/tomorrow").json()
    assert data["can"] == {"see_money": False, "statuses": ["in_production", "ready"], "close_shift": False}
    net, b = find_branch(data, point["id"])
    assert b["state"] == "sent" and b["order"]["items"]
    assert "amount" not in data["summary"] and "amount" not in net and "total_amount" not in b["order"]
    assert any(p["name"] == "Круассан классический" for p in data["products"])


def test_waiting_points_listed_for_all_roles(director_client, workshop_client):
    for c in (director_client, workshop_client):
        data = c.get("/api/admin/tomorrow").json()
        states = {b["state"] for n in data["networks"] for b in n["branches"]}
        assert states <= {"sent", "waiting", "overdue"} and "overdue" not in states   # до 22:00 просрочек нет


def test_clients_cannot_open_admin_tomorrow(point, staff_client, manager_client, client):
    for c in (point["barista"], staff_client, manager_client):
        assert c.get("/api/admin/tomorrow").status_code == 403
        assert c.get("/admin/tomorrow").status_code == 403
    assert client.get("/api/admin/tomorrow").status_code == 401
    assert client.get("/admin/tomorrow").status_code in (302, 303, 307)


def test_staff_roles_cannot_use_client_tomorrow(director_client, workshop_client):
    assert director_client.get("/api/app/tomorrow").status_code == 403
    assert workshop_client.get("/api/app/tomorrow").status_code == 403


def test_admin_page_renders_for_staff(director_client, deputy_client, workshop_client):
    for c in (director_client, deputy_client, workshop_client):
        r = c.get("/admin/tomorrow")
        assert r.status_code == 200 and "tomorrowBoard" in r.text
        assert 'href="/admin/tomorrow"' in r.text                 # пункт меню у всех трёх ролей


# ----------------------------- Правка без дублей -----------------------------

def test_edit_updates_same_order_and_feed_has_no_duplicates(point, products, director_client, db):
    order = db.scalar(select(Order).where(Order.branch_id == point["id"], Order.delivery_date == TOMORROW,
                                          Order.status != OrderStatus.CANCELLED))
    cr, cin = products["Круассан классический"], products["Синнабон классический"]
    for qty in (2, 3):
        r = point["barista"].put(f"/api/app/orders/{order.id}", json={
            "comment": "К 7:30", "items": [{"product_id": cr.id, "quantity": _min(cr) * qty},
                                           {"product_id": cin.id, "quantity": _min(cin)}]})
        assert r.status_code == 200, r.text
        assert r.json()["id"] == order.id and r.json()["number"] == order.number

    data = director_client.get("/api/admin/tomorrow").json()
    _, b = find_branch(data, point["id"])
    assert b["order"]["id"] == order.id and b["order"]["total_items"] == _min(cr) * 3 + _min(cin)
    # В точке по-прежнему ровно один заказ; в ленте — одно «создан» и одно схлопнутое «изменён ×2»
    mine = [e for e in data["events"] if e["order_id"] == order.id]
    assert [e["kind"] for e in mine].count("created") == 1
    upd = [e for e in mine if e["kind"] == "updated"]
    assert len(upd) == 1 and upd[0]["times"] == 2
    # В журнале при этом сохранены обе правки (аудит)
    db.expire_all()
    n = db.query(OrderStatusHistory).filter(OrderStatusHistory.order_id == order.id,
                                            OrderStatusHistory.from_status == OrderStatus.ACCEPTED,
                                            OrderStatusHistory.to_status == OrderStatus.ACCEPTED).count()
    assert n == 2


def test_order_detail_shows_edit_event(point, db):
    order = db.scalar(select(Order).where(Order.branch_id == point["id"], Order.delivery_date == TOMORROW,
                                          Order.status != OrderStatus.CANCELLED))
    r = point["barista"].get(f"/app/orders/{order.id}")
    assert r.status_code == 200 and "Заказ изменён" in r.text


# ----------------------------- Чужие точки и даты -----------------------------

def _foreign(db):
    return db.scalar(select(Branch).join(Network).where(Network.name == "Неро", Branch.name == "Киевская"))


def test_barista_cannot_send_for_foreign_branch(point, products, db):
    cr = products["Круассан классический"]
    other = _foreign(db)
    r = point["barista"].post("/api/app/orders", json=body(products, TOMORROW, ("Круассан классический", _min(cr)),
                                                           branch_id=other.id))
    assert r.status_code == 404


def test_manager_cannot_send_or_edit_foreign_network(point, products, db):
    cr = products["Круассан классический"]
    other = _foreign(db)
    r = point["manager"].post("/api/app/orders", json=body(products, TOMORROW, ("Круассан классический", _min(cr)),
                                                           branch_id=other.id))
    assert r.status_code == 404
    foreign_order = db.scalar(select(Order).where(Order.branch_id == other.id, Order.status != OrderStatus.CANCELLED))
    if foreign_order:
        payload = {"comment": None, "items": [{"product_id": cr.id, "quantity": _min(cr)}]}
        assert point["manager"].put(f"/api/app/orders/{foreign_order.id}", json=payload).status_code == 404
        assert point["manager"].post(f"/api/app/orders/{foreign_order.id}/cancel", json={}).status_code == 404
        assert point["manager"].get(f"/api/app/orders/{foreign_order.id}").status_code == 404


def test_manager_can_send_for_own_other_point(point, products, db):
    """Управляющий отправляет заказ на завтра за любую точку своей сети — он попадает в эту точку."""
    asanbay = db.scalar(select(Branch).join(Network).where(Network.name == "Zebra Coffee", Branch.name == "Асанбай"))
    existing = db.scalar(select(Order).where(Order.branch_id == asanbay.id, Order.delivery_date == TOMORROW,
                                             Order.status != OrderStatus.CANCELLED))
    if existing is None:
        cr = products["Круассан классический"]
        r = point["manager"].post("/api/app/orders", json=body(
            products, TOMORROW, ("Круассан классический", _min(cr)), branch_id=asanbay.id))
        assert r.status_code == 201, r.text
        assert r.json()["branch_id"] == asanbay.id
    data = point["manager"].get("/api/app/tomorrow").json()
    assert next(b for b in data["branches"] if b["branch_id"] == asanbay.id)["state"] == "sent"


@pytest.mark.parametrize("delta", [0, -1])
def test_no_orders_for_today_or_past(point, products, delta):
    cr = products["Круассан классический"]
    r = point["barista"].post("/api/app/orders", json=body(
        products, TODAY + timedelta(days=delta), ("Круассан классический", _min(cr))))
    assert r.status_code == 400


def test_after_deadline_tomorrow_is_locked(point, products, db, monkeypatch, director_client):
    monkeypatch.setattr(deadline, "now_local", lambda: at(TODAY, 22, 1))
    order = db.scalar(select(Order).where(Order.branch_id == point["id"], Order.delivery_date == TOMORROW,
                                          Order.status != OrderStatus.CANCELLED))
    cr = products["Круассан классический"]
    payload = {"comment": None, "items": [{"product_id": cr.id, "quantity": _min(cr)}]}
    assert point["barista"].put(f"/api/app/orders/{order.id}", json=payload).status_code == 409
    assert point["barista"].post(f"/api/app/orders/{order.id}/cancel", json={}).status_code == 409
    data = director_client.get("/api/admin/tomorrow").json()
    assert data["intake_open"] is False and data["seconds_left"] == 0
    _, b = find_branch(data, point["id"])
    assert b["order"]["editable_by_branch"] is False
    # Кто не отправил до 22:00 — «overdue»
    assert data["summary"]["overdue"] == sum(1 for n in data["networks"] for x in n["branches"]
                                             if x["state"] == "overdue")


# ----------------------------- Цех работает со статусами -----------------------------

def test_workshop_moves_tomorrow_order_and_branch_sees_it(point, workshop_client, deputy_client, db):
    order = db.scalar(select(Order).where(Order.branch_id == point["id"], Order.delivery_date == TOMORROW,
                                          Order.status != OrderStatus.CANCELLED))
    r = workshop_client.post(f"/api/admin/orders/{order.id}/status", json={"to_status": "in_production"})
    assert r.status_code == 200 and r.json()["status"] == "in_production"
    assert workshop_client.post(f"/api/admin/orders/{order.id}/status",
                                json={"to_status": "delivered"}).status_code == 403   # доставку — руководство
    r = workshop_client.post(f"/api/admin/orders/{order.id}/status", json={"to_status": "ready"})
    assert r.status_code == 200

    # Кофейня видит статус цеха и больше не может править заказ
    mine = point["barista"].get("/api/app/tomorrow").json()["branches"][0]
    assert mine["order"]["status"] == "ready" and mine["order"]["editable"] is False
    # Заместитель видит актуальный статус и событие в ленте
    data = deputy_client.get("/api/admin/tomorrow").json()
    _, b = find_branch(data, point["id"])
    assert b["order"]["status"] == "ready" and data["summary"]["status_counts"]["ready"] >= 1
    kinds = [(e["kind"], e["status"]) for e in data["events"] if e["order_id"] == order.id]
    assert ("status", "in_production") in kinds and ("status", "ready") in kinds


def test_explicit_date_param(director_client):
    day = TODAY + timedelta(days=5)
    data = director_client.get(f"/api/admin/tomorrow?date={day}").json()
    assert data["date"] == day.isoformat() and data["is_tomorrow"] is False
    assert director_client.get("/api/admin/tomorrow?date=not-a-date").status_code == 422
