"""Интеграционные тесты: авторизация, разграничение ролей, рендер страниц, seed-данные."""
from datetime import timedelta

from sqlalchemy import func, select

import seed
from app.core.deadline import now_local
from app.models import Category, Ingredient, Order, OrderStatus, Partner, Product, User


# ----------------------------- Seed -----------------------------

def test_seed_volumes(db):
    assert db.scalar(select(func.count(User.id)).where(User.role == "admin")) == 1
    assert db.scalar(select(func.count(Partner.id))) == 4
    assert db.scalar(select(func.count(Ingredient.id))) == 12
    assert db.scalar(select(func.count(Product.id))) == 8
    assert db.scalar(select(func.count(Category.id))) == 5
    # у каждого изделия есть ТТК минимум из 4 ингредиентов
    for p in db.scalars(select(Product)):
        assert p.tech_card and len(p.tech_card.items) >= 4


def test_seed_has_history_and_tomorrow_orders(db):
    today = now_local().date()
    tomorrow = today + timedelta(days=1)
    assert db.scalar(select(func.count(Order.id)).where(Order.delivery_date == tomorrow)) >= 3
    assert db.scalar(select(func.count(Order.id)).where(Order.delivery_date < today,
                                                    Order.status == OrderStatus.DELIVERED)) >= 15
    assert db.scalar(select(func.count(func.distinct(Order.delivery_date))).where(Order.delivery_date <= tomorrow)) == 9  # 7 дней + сегодня + завтра


def test_seed_order_totals_consistent(db):
    for o in db.scalars(select(Order)):
        assert o.total_items == sum(i.quantity for i in o.items)
        assert o.total_amount == sum(i.line_total for i in o.items)
        for i in o.items:  # кратность шагу заказа соблюдена
            assert i.quantity % i.product.order_step == 0


def test_partners_have_bishkek_addresses_and_kg_phones(db):
    for p in db.scalars(select(Partner)):
        assert p.address.startswith("г. Бишкек")
        assert p.phone.startswith("+996") and len(p.phone) == 13


# ----------------------------- Авторизация -----------------------------

def test_login_page_renders(client):
    r = client.get("/login")
    assert r.status_code == 200
    assert "BULO" in r.text and "Войти" in r.text


def test_wrong_password_rejected(client):
    r = client.post("/api/auth/login", json={"login": "admin", "password": "wrong-pass"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Неверный логин или пароль"


def test_unknown_login_same_message(client):
    r = client.post("/api/auth/login", json={"login": "nobody", "password": "whatever"})
    assert r.status_code == 401
    assert r.json()["detail"] == "Неверный логин или пароль"


def test_login_validation_error_is_readable(client):
    r = client.post("/api/auth/login", json={"login": "a", "password": ""})
    assert r.status_code == 422
    assert "detail" in r.json()


def test_admin_login_redirects_to_admin(client):
    r = client.post("/api/auth/login", json={"login": " ADMIN ", "password": seed.ADMIN_PASSWORD})
    assert r.status_code == 200 and r.json()["redirect"] == "/admin"
    assert client.get("/").headers["location"] == "/admin"


def test_partner_login_redirects_to_partner(partner_client):
    assert partner_client.get("/").headers["location"] == "/partner"


def test_logout_clears_session(admin_client):
    admin_client.get("/logout")
    assert admin_client.get("/admin").headers["location"] == "/login"


# ----------------------------- Роли -----------------------------

def test_anonymous_redirected_to_login(client):
    for url in ("/admin", "/partner", "/admin/ui-kit"):
        r = client.get(url)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_partner_cannot_open_admin(partner_client):
    r = partner_client.get("/admin")
    assert r.status_code == 403
    assert "Недостаточно прав" in r.text


def test_admin_cannot_open_partner_cabinet(admin_client):
    assert admin_client.get("/partner").status_code == 403


def test_blocked_partner_cannot_login(client, db):
    partner = db.scalar(select(Partner).where(Partner.name == "Кофейня «Самал»"))
    partner.is_active = False
    db.commit()
    try:
        r = client.post("/api/auth/login", json={"login": "samal", "password": "samal2026"})
        assert r.status_code == 403
        assert "заблокирован" in r.json()["detail"]
    finally:
        partner.is_active = True
        db.commit()


# ----------------------------- Страницы -----------------------------

def test_admin_dashboard_shows_kpi(admin_client):
    r = admin_client.get("/admin")
    assert r.status_code == 200
    for text in ("Сумма заказов", "Единиц выпечки", "Кофеен-заказчиков", "Статус смены", "сом"):
        assert text in r.text


def test_admin_pages_render(admin_client):
    for url in ("/admin/ui-kit", "/admin/production", "/admin/procurement", "/admin/products",
                "/admin/ingredients", "/admin/partners"):
        assert admin_client.get(url).status_code == 200, url


def test_partner_pages_render(partner_client):
    r = partner_client.get("/partner")
    assert r.status_code == 200
    assert "Арча Coffee" in r.text and "22:00" in r.text
    for url in ("/partner/catalog", "/partner/orders", "/partner/profile"):
        assert partner_client.get(url).status_code == 200, url


def test_404_page_is_branded(client):
    r = client.get("/no-such-page")
    assert r.status_code == 404 and "BULO" in r.text
