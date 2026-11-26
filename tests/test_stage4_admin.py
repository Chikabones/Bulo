"""
Тесты этапа 4 (администратор): каталог и стоп-лист, справочник сырья,
конструктор ТТК с пересчётом себестоимости, партнёры и выдача доступа.
"""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import Ingredient, Partner, Product
from app.schemas.admin import normalize_kg_phone


def _id(db, model, name):
    return db.scalar(select(model.id).where(model.name == name))


# ----------------------------- Доступ -----------------------------

@pytest.mark.parametrize("url", ["/api/admin/products", "/api/admin/ingredients", "/api/admin/partners",
                                 "/api/admin/techcards/1"])
def test_partner_cannot_use_admin_api(partner_client, url):
    assert partner_client.get(url).status_code == 403


def test_admin_pages_render(admin_client, db):
    pid = _id(db, Product, "Синнабон классический")
    partner_id = _id(db, Partner, "Арча Coffee")
    for url in ("/admin/products", "/admin/ingredients", f"/admin/techcards/{pid}",
                "/admin/partners", f"/admin/partners/{partner_id}"):
        r = admin_client.get(url)
        assert r.status_code == 200, url
    assert admin_client.get("/admin/techcards/99999").status_code == 404
    assert admin_client.get("/admin/partners/99999").status_code == 404


# ----------------------------- Каталог -----------------------------

def test_products_list_has_cost_and_margin(admin_client):
    items = admin_client.get("/api/admin/products").json()
    cinnabon = next(p for p in items if p["name"] == "Синнабон классический")
    assert cinnabon["cost"] == 86.52 and cinnabon["margin_percent"] == 42.3
    assert cinnabon["margin_level"] == "mid" and cinnabon["has_recipe"] is True


def _product_body(db, **over):
    body = {"name": "Круассан миндальный", "category_id": _id(db, __import__("app.models", fromlist=["Category"]).Category, "Круассаны"),
            "description": "С миндальным кремом", "weight_g": 90, "order_step": 5, "min_qty": 10,
            "wholesale_price": 140, "is_available": True}
    body.update(over)
    return body


def test_create_update_product(admin_client, db):
    r = admin_client.post("/api/admin/products", json=_product_body(db))
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["has_recipe"] is False and p["cost"] == 0  # пустая ТТК создаётся автоматически

    r = admin_client.put(f"/api/admin/products/{p['id']}", json=_product_body(db, wholesale_price=150, weight_g=95))
    assert r.status_code == 200 and r.json()["wholesale_price"] == 150 and r.json()["weight_g"] == 95

    # Дубликат названия (без учёта регистра)
    r = admin_client.post("/api/admin/products", json=_product_body(db, name="круассан МИНДАЛЬНЫЙ"))
    assert r.status_code == 409


@pytest.mark.parametrize("over, message", [
    ({"min_qty": 7}, "кратна"),
    ({"min_qty": 3}, "не меньше шага"),
    ({"wholesale_price": 0}, "Цена"),
    ({"weight_g": -5}, "Вес"),
    ({"name": "X"}, "Название"),
])
def test_product_validation_messages_in_russian(admin_client, db, over, message):
    r = admin_client.post("/api/admin/products", json=_product_body(db, **{"name": "Тест валидации", **over}))
    assert r.status_code == 422
    assert message in r.json()["detail"]


def test_stop_list_hides_product_from_partner(admin_client, partner_client, db):
    pid = _id(db, Product, "Тарт шоколадный")
    r = admin_client.patch(f"/api/admin/products/{pid}/availability", json={"is_available": False})
    assert r.status_code == 200 and r.json()["is_available"] is False
    names = {p["name"] for p in partner_client.get("/api/partner/catalog").json()["products"]}
    assert "Тарт шоколадный" not in names
    admin_client.patch(f"/api/admin/products/{pid}/availability", json={"is_available": True})
    names = {p["name"] for p in partner_client.get("/api/partner/catalog").json()["products"]}
    assert "Тарт шоколадный" in names


def test_archive_and_restore(admin_client, db):
    p = admin_client.post("/api/admin/products", json=_product_body(db, name="Слойка сезонная")).json()
    assert admin_client.post(f"/api/admin/products/{p['id']}/archive").status_code == 200
    assert p["id"] not in {x["id"] for x in admin_client.get("/api/admin/products").json()}
    assert p["id"] in {x["id"] for x in admin_client.get("/api/admin/products?archived=true").json()}
    restored = admin_client.post(f"/api/admin/products/{p['id']}/restore").json()
    assert restored["is_archived"] is False and restored["is_available"] is False  # вернулась в стоп-листе


# ----------------------------- Сырьё -----------------------------

def test_ingredients_list_shows_usage(admin_client):
    items = admin_client.get("/api/admin/ingredients").json()
    flour = next(i for i in items if i["name"] == "Мука пшеничная в/с")
    assert flour["unit_label"] == "кг" and flour["recipe_unit"] == "г"
    assert "Синнабон классический" in flour["used_in"]


def test_ingredient_crud(admin_client):
    r = admin_client.post("/api/admin/ingredients", json={"name": "Миндаль лепестки", "unit": "kg",
                                                         "price_per_unit": 1650, "stock_qty": 1.5})
    assert r.status_code == 201
    ing = r.json()
    assert admin_client.post("/api/admin/ingredients", json={"name": "миндаль лепестки", "unit": "kg",
                                                             "price_per_unit": 1}).status_code == 409
    r = admin_client.patch(f"/api/admin/ingredients/{ing['id']}", json={"stock_qty": 2.25})
    assert r.json()["stock_qty"] == 2.25
    assert admin_client.delete(f"/api/admin/ingredients/{ing['id']}").status_code == 204


def test_cannot_delete_or_change_unit_of_used_ingredient(admin_client, db):
    iid = _id(db, Ingredient, "Корица молотая")
    r = admin_client.delete(f"/api/admin/ingredients/{iid}")
    assert r.status_code == 409 and "Синнабон" in r.json()["detail"]
    r = admin_client.put(f"/api/admin/ingredients/{iid}", json={"name": "Корица молотая", "unit": "pcs",
                                                                "price_per_unit": 1200, "stock_qty": 0.4})
    assert r.status_code == 409


def test_price_change_recalculates_cost(admin_client, db):
    """Подорожание масла сразу меняет себестоимость синнабона."""
    iid = _id(db, Ingredient, "Масло сливочное 82,5%")
    pid = _id(db, Product, "Синнабон классический")
    before = admin_client.get(f"/api/admin/techcards/{pid}").json()["unit_cost"]
    admin_client.patch(f"/api/admin/ingredients/{iid}", json={"price_per_unit": 950})  # +100 сом/кг
    after = admin_client.get(f"/api/admin/techcards/{pid}").json()["unit_cost"]
    # 25 г масла × 0,1 сом/г = +2,5 сом; с потерями 3% = +2,575 → округление до тыйына
    assert round(after - before, 2) in (2.57, 2.58)
    admin_client.patch(f"/api/admin/ingredients/{iid}", json={"price_per_unit": 850})


# ----------------------------- ТТК -----------------------------

def test_save_tech_card_and_cost(admin_client, db):
    pid = admin_client.post("/api/admin/products", json=_product_body(db, name="Круассан тестовый",
                                                                    wholesale_price=100)).json()["id"]
    flour, butter = _id(db, Ingredient, "Мука пшеничная в/с"), _id(db, Ingredient, "Масло сливочное 82,5%")
    eggs = _id(db, Ingredient, "Яйцо куриное С0")
    body = {"output_qty": 10, "waste_percent": 10, "process_notes": "  Ламинирование 3×3  ",
            "items": [{"ingredient_id": flour, "quantity": 500}, {"ingredient_id": butter, "quantity": 300},
                      {"ingredient_id": eggs, "quantity": 2}]}
    r = admin_client.put(f"/api/admin/techcards/{pid}", json=body)
    assert r.status_code == 200, r.text
    card = r.json()
    # (500 г × 55/1000 + 300 г × 850/1000 + 2 × 13) / 10 × 1,1 = (27,5 + 255 + 26) / 10 × 1,1 = 33,935 → 33,94
    assert card["unit_cost"] == 33.94
    assert card["margin_percent"] == 66.1
    assert card["process_notes"] == "Ламинирование 3×3"
    assert len(card["items"]) == 3

    # Повторное сохранение с теми же ингредиентами (уникальность строк не мешает)
    body["items"][0]["quantity"] = 600
    assert admin_client.put(f"/api/admin/techcards/{pid}", json=body).status_code == 200


def test_tech_card_validation(admin_client, db):
    pid = _id(db, Product, "Тарт шоколадный")
    flour = _id(db, Ingredient, "Мука пшеничная в/с")
    dup = {"output_qty": 1, "waste_percent": 0, "items": [{"ingredient_id": flour, "quantity": 10},
                                                          {"ingredient_id": flour, "quantity": 20}]}
    assert admin_client.put(f"/api/admin/techcards/{pid}", json=dup).status_code == 422
    bad = {"output_qty": 1, "waste_percent": 0, "items": [{"ingredient_id": 99999, "quantity": 10}]}
    assert admin_client.put(f"/api/admin/techcards/{pid}", json=bad).status_code == 400
    assert admin_client.put(f"/api/admin/techcards/{pid}", json={**dup, "items": []}).status_code == 422


# ----------------------------- Партнёры -----------------------------

@pytest.mark.parametrize("raw, expected", [
    ("+996 555 123 456", "+996555123456"), ("0555 123 456", "+996555123456"),
    ("555123456", "+996555123456"), ("+996(700)11-22-33", "+996700112233"),
])
def test_phone_normalization(raw, expected):
    assert normalize_kg_phone(raw) == expected


def test_phone_rejects_wrong_length():
    with pytest.raises(ValueError):
        normalize_kg_phone("+996 555 12")


def _partner_body(**over):
    body = {"name": "Кофейня «Жибек»", "legal_name": "ИП Токтогулова А.", "address": "г. Бишкек, ул. Токтогула, 125",
            "delivery_notes": "Вход с торца", "contact_person": "Алтынай Токтогулова", "phone": "0700 98 76 54",
            "email": "", "route_order": 5}
    body.update(over)
    return body


def test_create_partner_generates_working_credentials(admin_client):
    r = admin_client.post("/api/admin/partners", json=_partner_body())
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["partner"]["phone"] == "+996700987654"
    creds = data["credentials"]
    assert creds["login"] == "zhibek" and len(creds["password"]) == 10

    # Выданный доступ действительно работает
    with TestClient(app, follow_redirects=False) as c:
        r = c.post("/api/auth/login", json=creds)
        assert r.status_code == 200 and r.json()["redirect"] == "/partner"

    # Пароль в открытом виде больше нигде не отдаётся
    listing = admin_client.get("/api/admin/partners").text
    assert creds["password"] not in listing


def test_duplicate_partner_and_login(admin_client):
    assert admin_client.post("/api/admin/partners", json=_partner_body()).status_code == 409
    r = admin_client.post("/api/admin/partners", json=_partner_body(name="Кофейня Новая", login="archa"))
    assert r.status_code == 409 and "занят" in r.json()["detail"]


def test_generated_login_gets_suffix_when_taken(admin_client):
    r = admin_client.post("/api/admin/partners", json=_partner_body(name="Жибек", phone="+996555000111"))
    assert r.json()["credentials"]["login"] == "zhibek2"


def test_partner_validation(admin_client):
    r = admin_client.post("/api/admin/partners", json=_partner_body(name="Кофейня Х", phone="123"))
    assert r.status_code == 422 and "Телефон" in r.json()["detail"]
    r = admin_client.post("/api/admin/partners", json=_partner_body(name="Кофейня Y", email="not-an-email"))
    assert r.status_code == 422 and "e-mail" in r.json()["detail"]


def test_block_partner_kicks_out_and_unblock(admin_client, db):
    pid = _id(db, Partner, "Кофейня «Тоо»")
    with TestClient(app, follow_redirects=False) as barista:
        assert barista.post("/api/auth/login", json={"login": "too", "password": "too2026"}).status_code == 200
        assert barista.get("/api/partner/catalog").status_code == 200

        r = admin_client.patch(f"/api/admin/partners/{pid}/status", json={"is_active": False})
        assert r.status_code == 200 and r.json()["is_active"] is False
        # Открытая сессия сразу перестаёт работать
        assert barista.get("/api/partner/catalog").status_code == 401
        assert barista.post("/api/auth/login", json={"login": "too", "password": "too2026"}).status_code == 403

        admin_client.patch(f"/api/admin/partners/{pid}/status", json={"is_active": True})
        assert barista.post("/api/auth/login", json={"login": "too", "password": "too2026"}).status_code == 200


def test_reset_password(admin_client, db):
    pid = _id(db, Partner, "Brew & Bake Асанбай")
    creds = admin_client.post(f"/api/admin/partners/{pid}/reset-password").json()["credentials"]
    assert creds["login"] == "brewbake"
    with TestClient(app, follow_redirects=False) as c:
        assert c.post("/api/auth/login", json={"login": "brewbake", "password": "brew2026"}).status_code == 401
        assert c.post("/api/auth/login", json=creds).status_code == 200


def test_update_partner(admin_client, db):
    pid = _id(db, Partner, "Кофейня «Самал»")
    body = _partner_body(name="Кофейня «Самал»", address="г. Бишкек, бул. Эркиндик, 35", phone="+996557456783",
                         contact_person="Бакыт Осмонов", route_order=3)
    r = admin_client.put(f"/api/admin/partners/{pid}", json={**body, "delivery_notes": "Новый вход с бульвара"})
    assert r.status_code == 200 and r.json()["delivery_notes"] == "Новый вход с бульвара"


def test_partners_list_stats(admin_client):
    items = admin_client.get("/api/admin/partners").json()
    archa = next(p for p in items if p["name"] == "Арча Coffee")
    assert archa["orders_30"] >= 7 and archa["amount_30"] > 0 and archa["login"] == "archa"
    assert Decimal(str(archa["amount_30"])) > Decimal("10000")
