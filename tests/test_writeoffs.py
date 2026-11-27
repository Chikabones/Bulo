"""Списания: отправка кофейней, область видимости, отчёт для цеха и руководства."""
from datetime import timedelta

from sqlalchemy import select

from app.core.deadline import now_local
from app.models import Branch, Network, Product, WriteOff

TODAY = now_local().date()


def _pid(db, name):
    return db.scalar(select(Product.id).where(Product.name == name))


def _branch(db, network, name):
    return db.scalar(select(Branch).join(Network).where(Network.name == network, Branch.name == name))


def body(db, day=TODAY, branch_id=None, **over):
    b = {"write_off_date": day.isoformat(), "items": [
        {"product_id": _pid(db, "Синнабон классический"), "quantity": 3, "reason": "unsold"},
        {"product_id": _pid(db, "Тарт шоколадный"), "quantity": 1, "reason": "damaged", "comment": "Помят"},
    ]}
    if branch_id:
        b["branch_id"] = branch_id
    b.update(over)
    return b


def test_staff_sends_write_off(staff_client, db):
    r = staff_client.post("/api/app/write-offs", json=body(db))
    assert r.status_code == 201 and r.json() == {"created": 2, "quantity": 4}
    items = staff_client.get("/api/app/write-offs").json()["items"]
    mine = [w for w in items if w["date"] == TODAY.isoformat() and w["comment"] == "Помят"]
    assert mine and mine[0]["reason_label"] == "Повреждено при доставке" and mine[0]["deletable"]
    w = db.get(WriteOff, mine[0]["id"])
    assert w.branch.name == "Чуй" and w.amount == w.unit_price


def test_write_off_date_rules(staff_client, db):
    assert staff_client.post("/api/app/write-offs", json=body(db, TODAY + timedelta(days=1))).status_code == 400
    assert staff_client.post("/api/app/write-offs", json=body(db, TODAY - timedelta(days=10))).status_code == 400
    assert staff_client.post("/api/app/write-offs", json=body(db, TODAY - timedelta(days=2))).status_code == 201


def test_write_off_validation(staff_client, db):
    bad = body(db)
    bad["items"][0]["reason"] = "lost"
    assert staff_client.post("/api/app/write-offs", json=bad).status_code == 422
    bad = body(db)
    bad["items"][0]["quantity"] = 0
    assert staff_client.post("/api/app/write-offs", json=bad).status_code == 422
    assert staff_client.post("/api/app/write-offs", json={**body(db), "items": []}).status_code == 422


def test_delete_same_day_only(staff_client, db):
    items = staff_client.get("/api/app/write-offs").json()["items"]
    today_item = next(w for w in items if w["deletable"])
    assert staff_client.delete(f"/api/app/write-offs/{today_item['id']}").status_code == 204
    old = next(w for w in items if not w["deletable"])            # из seed — отправлено в прошлые дни
    assert staff_client.delete(f"/api/app/write-offs/{old['id']}").status_code == 409


def test_scope(staff_client, manager_client, nero_client, db):
    tsum = _branch(db, "Zebra Coffee", "ЦУМ")
    assert staff_client.post("/api/app/write-offs", json=body(db, branch_id=tsum.id)).status_code == 404
    assert manager_client.post("/api/app/write-offs", json=body(db, branch_id=tsum.id)).status_code == 201
    assert nero_client.post("/api/app/write-offs", json=body(db, branch_id=tsum.id)).status_code == 404
    foreign = db.scalar(select(WriteOff).where(WriteOff.branch_id == tsum.id))
    assert nero_client.delete(f"/api/app/write-offs/{foreign.id}").status_code == 404


def test_report_filters(workshop_client, director_client, db):
    frm = TODAY - timedelta(days=6)
    all_ = director_client.get(f"/api/admin/write-offs?date_from={frm}&date_to={TODAY}").json()
    assert all_["totals"]["branches"] >= 5 and all_["by_reason"] and all_["by_product"]
    assert sum(r["quantity"] for r in all_["rows"]) == all_["totals"]["quantity"]
    nero = db.scalar(select(Network).where(Network.name == "Неро"))
    only = workshop_client.get(f"/api/admin/write-offs?date_from={frm}&date_to={TODAY}&network_id={nero.id}").json()
    assert only["rows"] and {r["network"] for r in only["rows"]} == {"Неро"}
    chui = _branch(db, "Zebra Coffee", "Чуй")
    one = workshop_client.get(f"/api/admin/write-offs?date_from={TODAY}&date_to={TODAY}&branch_id={chui.id}").json()
    assert {r["branch"] for r in one["rows"]} == {"Zebra Coffee · Чуй"}
    assert workshop_client.get(f"/api/admin/write-offs?date_from={TODAY}&date_to={frm}").status_code == 422


def test_clients_cannot_see_report(staff_client, manager_client):
    assert staff_client.get("/api/admin/write-offs").status_code == 403
    assert manager_client.get("/admin/write-offs").status_code == 403
