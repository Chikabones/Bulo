"""
Сети, филиалы и аккаунты: кто что может создавать и менять.
Главное правило: управляющий сети работает ТОЛЬКО со своей сетью.
"""
from sqlalchemy import select

from app.models import Branch, Network, User
from tests.conftest import login


def _net(db, name):
    return db.scalar(select(Network).where(Network.name == name))


def _branch(db, network, name):
    return db.scalar(select(Branch).join(Network).where(Network.name == network, Branch.name == name))


BR = {"name": "Политех", "address": "г. Бишкек, пр. Мира, 66", "phone": "0700 30 01 77"}


# ----------------------------- Управляющий сети -----------------------------

def test_manager_adds_branch_to_own_network_only(manager_client, db):
    nero = _net(db, "Неро")
    r = manager_client.post("/api/app/branches", json={**BR, "network_id": nero.id})  # подмена сети игнорируется
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["network"] == "Zebra Coffee" and b["phone"] == "+996700300177" and b["is_active"]
    assert any(x["name"] == "Политех" for x in manager_client.get("/api/app/branches").json())
    # Новый филиал сразу доступен в переключателе
    assert "Политех" in [x["name"] for x in manager_client.get("/api/app/context").json()["branches"]]


def test_manager_duplicate_branch_name(manager_client):
    assert manager_client.post("/api/app/branches", json={**BR, "name": "политех"}).status_code == 409


def test_manager_cannot_touch_other_network(manager_client, db):
    kiev = _branch(db, "Неро", "Киевская")
    assert manager_client.put(f"/api/app/branches/{kiev.id}", json=BR).status_code == 404
    assert manager_client.patch(f"/api/app/branches/{kiev.id}/active", json={"is_active": False}).status_code == 404
    staff = db.scalar(select(User).where(User.login == "nero_kievskaya"))
    assert manager_client.post(f"/api/app/staff/{staff.id}/reset-password").status_code == 404
    assert manager_client.patch(f"/api/app/staff/{staff.id}/active", json={"is_active": False}).status_code == 404
    r = manager_client.post("/api/app/staff", json={"full_name": "Чужой", "role": "branch_staff", "branch_id": kiev.id})
    assert r.status_code == 404


def test_manager_edits_and_disables_own_branch(manager_client, db):
    b = _branch(db, "Zebra Coffee", "Политех")
    r = manager_client.put(f"/api/app/branches/{b.id}", json={**BR, "delivery_notes": "Вход с торца"})
    assert r.status_code == 200 and r.json()["delivery_notes"] == "Вход с торца"
    assert manager_client.patch(f"/api/app/branches/{b.id}/active", json={"is_active": False}).json()["is_active"] is False
    assert manager_client.patch(f"/api/app/branches/{b.id}/active", json={"is_active": True}).json()["is_active"] is True


def test_manager_creates_barista_bound_to_branch(manager_client, db):
    b = _branch(db, "Zebra Coffee", "Политех")
    r = manager_client.post("/api/app/staff", json={"full_name": "Мээрим Асанова", "role": "branch_staff",
                                                    "branch_id": b.id})
    assert r.status_code == 201, r.text
    creds = r.json()["credentials"]
    assert creds["login"].startswith("zebra_coffee_") and len(creds["password"]) == 10
    barista = login(creds["login"], creds["password"])
    ctx = barista.get("/api/app/context").json()
    assert [x["name"] for x in ctx["branches"]] == ["Политех"] and ctx["is_manager"] is False
    # Пароль в открытом виде больше нигде не отдаётся
    assert creds["password"] not in manager_client.get("/api/app/branches").text


def test_manager_cannot_create_other_roles(manager_client, db):
    for role in ("network_manager", "workshop", "director"):
        r = manager_client.post("/api/app/staff", json={"full_name": "Кто-то", "role": role,
                                                        "network_id": _net(db, "Zebra Coffee").id})
        assert r.status_code == 403


def test_branch_staff_cannot_manage(staff_client):
    assert staff_client.post("/api/app/branches", json=BR).status_code == 403
    assert staff_client.post("/api/app/staff", json={"full_name": "X Y", "role": "branch_staff"}).status_code == 403


# ----------------------------- Руководство -----------------------------

def test_director_creates_network_manager_and_branch(director_client, db):
    r = director_client.post("/api/admin/networks", json={"name": "Тестовая сеть", "kind": "chain"})
    assert r.status_code == 201
    net_id = r.json()["id"]
    r = director_client.post("/api/admin/branches", json={**BR, "name": "Центр", "network_id": net_id})
    assert r.status_code == 201 and r.json()["display_name"] == "Тестовая сеть · Центр"
    r = director_client.post("/api/admin/users", json={"full_name": "Управ Тестовый", "role": "network_manager",
                                                       "network_id": net_id, "login": "test_manager"})
    assert r.status_code == 201
    mgr = login("test_manager", r.json()["credentials"]["password"])
    assert [b["name"] for b in mgr.get("/api/app/branches").json()] == ["Центр"]


def test_user_role_binding_validation(director_client, db):
    r = director_client.post("/api/admin/users", json={"full_name": "Без филиала", "role": "branch_staff"})
    assert r.status_code == 422 and "филиал" in r.json()["detail"]
    r = director_client.post("/api/admin/users", json={"full_name": "Без сети", "role": "network_manager"})
    assert r.status_code == 422
    single = _net(db, "Одиночные кофейни")
    r = director_client.post("/api/admin/users", json={"full_name": "Управ", "role": "network_manager",
                                                       "network_id": single.id})
    assert r.status_code == 422
    assert director_client.post("/api/admin/users", json={"full_name": "Дубль", "role": "workshop",
                                                          "login": "director"}).status_code == 409


def test_deputy_cannot_manage_director(deputy_client, db):
    r = deputy_client.post("/api/admin/users", json={"full_name": "Новый директор", "role": "director"})
    assert r.status_code == 403
    director = db.scalar(select(User).where(User.login == "director"))
    assert deputy_client.post(f"/api/admin/users/{director.id}/reset-password").status_code == 403
    assert deputy_client.post("/api/admin/users", json={"full_name": "Пекарь Цеха", "role": "workshop"}).status_code == 201
    assert "director" not in [r["value"] for r in deputy_client.get("/api/admin/users").json()["roles"]]


def test_cannot_disable_self(director_client, db):
    me = db.scalar(select(User).where(User.login == "director"))
    assert director_client.patch(f"/api/admin/users/{me.id}/active", json={"is_active": False}).status_code == 409


def test_reset_password_and_disable(director_client, db):
    u = db.scalar(select(User).where(User.login == "zerno_djal"))
    creds = director_client.post(f"/api/admin/users/{u.id}/reset-password").json()["credentials"]
    c = login(creds["login"], creds["password"])
    assert c.get("/api/app/catalog").status_code == 200
    director_client.patch(f"/api/admin/users/{u.id}/active", json={"is_active": False})
    assert c.get("/api/app/catalog").status_code == 401
    director_client.patch(f"/api/admin/users/{u.id}/active", json={"is_active": True})


def test_networks_list(director_client, workshop_client):
    nets = {n["name"]: n for n in director_client.get("/api/admin/networks").json()}
    assert nets["Zebra Coffee"]["managers"] == 1 and nets["Zebra Coffee"]["branches_total"] >= 4
    assert workshop_client.get("/api/admin/networks").status_code == 403
    assert workshop_client.get("/api/admin/networks-brief").status_code == 200
