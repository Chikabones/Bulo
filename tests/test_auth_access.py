"""
Вход, закрытость системы и разграничение прав пяти ролей:
director, deputy, workshop, network_manager, branch_staff.
"""
import pytest
from sqlalchemy import func, select

from fastapi.testclient import TestClient

from app.main import app
from app.models import Branch, Network, User, UserRole
from tests.conftest import CREDS, login


def client_post_login(login_: str, password: str):
    with TestClient(app) as c:
        return c.post("/api/auth/login", json={"login": login_, "password": password})


# ----------------------------- Тестовые данные -----------------------------

def test_seed_structure(db):
    nets = {n.name: n for n in db.scalars(select(Network))}
    assert set(nets) == {"Zebra Coffee", "Неро", "Зерно", "Одиночные кофейни"}
    count = dict(db.execute(select(Network.name, func.count(Branch.id)).join(Branch).group_by(Network.name)).all())
    assert count["Zebra Coffee"] >= 3 and count["Неро"] >= 2 and count["Зерно"] == 2 and count["Одиночные кофейни"] >= 2
    roles = dict(db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all())
    for role in UserRole:
        assert roles.get(role, 0) >= 1, role
    for b in db.scalars(select(Branch)):
        assert b.address.startswith("г. Бишкек") and b.phone.startswith("+996")


# ----------------------------- Вход -----------------------------

@pytest.mark.parametrize("key, home", [
    ("director", "/admin"), ("deputy", "/admin"), ("workshop", "/admin/production"),
    ("manager", "/app"), ("staff", "/app"),
])
def test_login_redirects_by_role(client, key, home):
    login_, pwd = CREDS[key]
    r = client.post("/api/auth/login", json={"login": login_.upper(), "password": pwd})
    assert r.status_code == 200 and r.json()["redirect"] == home


def test_wrong_password_and_unknown_login_same_message(client):
    a = client.post("/api/auth/login", json={"login": "director", "password": "wrong-pass"})
    b = client.post("/api/auth/login", json={"login": "nobody", "password": "whatever"})
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"] == "Неверный логин или пароль"


def test_login_throttled_after_five_failures(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"login": "deputy", "password": "bad-pass"}).status_code == 401
    r = client.post("/api/auth/login", json={"login": "deputy", "password": "deputy2026"})
    assert r.status_code == 429 and "попыток" in r.json()["detail"]


def test_no_public_registration(client):
    for url in ("/register", "/signup", "/api/auth/register", "/api/register"):
        assert client.get(url).status_code == 404
        assert client.post(url, json={}).status_code in (404, 405)


# ----------------------------- Закрытость -----------------------------

@pytest.mark.parametrize("url", [
    "/admin", "/admin/production", "/admin/write-offs", "/admin/networks", "/admin/users",
    "/app", "/app/order", "/app/write-offs", "/app/orders", "/app/branches", "/app/profile",
    "/admin/export/route.pdf", "/docs", "/openapi.json",
])
def test_pages_require_login(client, url):
    r = client.get(url)
    assert r.status_code in (303, 401)
    if r.status_code == 303:
        assert r.headers["location"] == "/login"


@pytest.mark.parametrize("url", ["/api/app/catalog", "/api/app/orders", "/api/admin/production?date=2030-01-01",
                                 "/api/admin/users", "/api/admin/write-offs"])
def test_api_requires_login(client, url):
    r = client.get(url)
    assert r.status_code == 401 and r.json()["detail"] == "Требуется вход в систему"


def test_public_endpoints(client):
    assert client.get("/login").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/static/css/app.css").status_code == 200


def test_docs_only_for_management(director_client, workshop_client, staff_client):
    assert director_client.get("/docs").status_code == 200
    assert director_client.get("/openapi.json").json()["info"]["title"] == "BULO B2B"
    assert workshop_client.get("/docs").status_code == 403
    assert staff_client.get("/openapi.json").status_code == 403


def test_security_headers(client):
    r = client.get("/login")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_api_rejects_form_posts(staff_client):
    """Изменяющие запросы к API — только JSON (защита от CSRF через HTML-формы)."""
    r = staff_client.post("/api/app/orders", data={"delivery_date": "2030-01-01"},
                          headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415


# ----------------------------- Матрица прав -----------------------------

MGMT_PAGES = ["/admin", "/admin/networks", "/admin/users", "/admin/products", "/admin/ingredients"]
STAFF_PAGES = ["/admin/production", "/admin/procurement", "/admin/write-offs"]
CLIENT_PAGES = ["/app/order", "/app/write-offs", "/app/orders", "/app/profile"]


@pytest.mark.parametrize("fixture", ["director_client", "deputy_client"])
def test_management_sees_everything_admin(request, fixture):
    c = request.getfixturevalue(fixture)
    for url in MGMT_PAGES + STAFF_PAGES:
        assert c.get(url).status_code == 200, url
    for url in CLIENT_PAGES:
        assert c.get(url).status_code == 403, url


def test_workshop_access(workshop_client):
    for url in STAFF_PAGES:
        assert workshop_client.get(url).status_code == 200, url
    for url in MGMT_PAGES + CLIENT_PAGES:
        assert workshop_client.get(url).status_code == 403, url


@pytest.mark.parametrize("fixture", ["manager_client", "staff_client"])
def test_clients_only_see_client_area(request, fixture):
    c = request.getfixturevalue(fixture)
    for url in CLIENT_PAGES:
        assert c.get(url).status_code == 200, url
    for url in MGMT_PAGES + STAFF_PAGES:
        assert c.get(url).status_code == 403, url
    assert c.get("/api/admin/production?date=2030-01-01").status_code == 403


def test_branches_tab_only_for_manager(manager_client, staff_client):
    assert manager_client.get("/app/branches").status_code == 200
    assert staff_client.get("/app/branches").status_code == 403
    assert staff_client.get("/api/app/branches").status_code == 403


def test_client_nav_has_no_statistics(staff_client, manager_client):
    """Кофейням статистику не показываем: ни в профиле, ни в заявках."""
    for c in (staff_client, manager_client):
        html = c.get("/app/profile").text
        assert "Средний чек" not in html and "За 30 дней" not in html
    assert "Филиалы" in manager_client.get("/app/order").text
    assert "/app/branches" not in staff_client.get("/app/order").text


# ----------------------------- Блокировки -----------------------------

def test_disabled_branch_blocks_its_staff(director_client, db):
    b = db.scalar(select(Branch).where(Branch.name == "Кофейня «Тоо»"))
    barista = login(*CREDS["staff_too"])
    assert barista.get("/api/app/catalog").status_code == 200
    director_client.patch(f"/api/admin/branches/{b.id}/active", json={"is_active": False})
    try:
        assert barista.get("/api/app/catalog").status_code == 401          # сессия закрыта сразу
        r = barista.post("/api/auth/login", json={"login": CREDS["staff_too"][0], "password": CREDS["staff_too"][1]})
        assert r.status_code == 403 and "Филиал отключён" in r.json()["detail"]
    finally:
        director_client.patch(f"/api/admin/branches/{b.id}/active", json={"is_active": True})


def test_disabled_network_blocks_manager(director_client, db):
    net = db.scalar(select(Network).where(Network.name == "Зерно"))
    director_client.patch(f"/api/admin/networks/{net.id}/active", json={"is_active": False})
    try:
        r = client_post_login("zerno", "zerno2026")
        assert r.status_code == 403 and "сети" in r.json()["detail"]
    finally:
        director_client.patch(f"/api/admin/networks/{net.id}/active", json={"is_active": True})
