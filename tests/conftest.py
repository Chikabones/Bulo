"""
Общие фикстуры тестов. Тесты работают на ОТДЕЛЬНОЙ временной базе SQLite,
которая создаётся миграциями и заполняется seed-данными — рабочая bulo.db не трогается.

Клиенты по ролям (у каждого свой cookie-jar):
    director_client / admin_client — гендиректор      deputy_client   — заместитель
    workshop_client                — сотрудник цеха   manager_client  — управляющий Zebra Coffee
    staff_client / partner_client  — бариста филиала Zebra Coffee · Чуй
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Путь к временной БД задаём ДО импорта приложения (engine создаётся при импорте).
# По умолчанию — временный SQLite. Для прогона на PostgreSQL задайте TEST_DATABASE_URL
# (ОТДЕЛЬНАЯ тестовая база: все её таблицы будут удалены), например:
#   TEST_DATABASE_URL=postgresql+psycopg://bulo:bulo_test@127.0.0.1:55432/bulo_test
_TMP_DB = Path(tempfile.gettempdir()) / "bulo_test.db"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP_DB.as_posix()}"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.routers.auth import reset_login_throttle  # noqa: E402

# Тестовые доступы из seed.py
CREDS = {
    "director": ("director", "director2026"),
    "deputy": ("deputy", "deputy2026"),
    "workshop": ("workshop", "workshop2026"),
    "manager": ("zebra", "zebra2026"),
    "manager_nero": ("nero", "nero2026"),
    "staff": ("zebra_chui", seed.staff_password("zebra_chui")),
    "staff_too": ("too", seed.staff_password("too")),
}


@pytest.fixture(scope="session", autouse=True)
def database():
    """Один раз на прогон: чистая схема (через миграции) + тестовые данные."""
    seed.reset_database()
    seed.run_migrations()
    with SessionLocal() as db:
        seed.seed(db)
    yield
    seed.reset_database()


@pytest.fixture(autouse=True)
def _no_throttle():
    """Счётчик неудачных входов не должен переноситься между тестами."""
    reset_login_throttle()
    yield
    reset_login_throttle()


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    """Анонимный HTTP-клиент."""
    with TestClient(app, follow_redirects=False) as c:
        yield c


def login(login_: str, password: str) -> TestClient:
    c = TestClient(app, follow_redirects=False)
    r = c.post("/api/auth/login", json={"login": login_, "password": password})
    assert r.status_code == 200, r.text
    return c


def _role_client(key: str):
    c = login(*CREDS[key])
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def director_client():
    yield from _role_client("director")


@pytest.fixture
def admin_client():
    """Синоним гендиректора (полный доступ) — для тестов каталога и ТТК."""
    yield from _role_client("director")


@pytest.fixture
def deputy_client():
    yield from _role_client("deputy")


@pytest.fixture
def workshop_client():
    yield from _role_client("workshop")


@pytest.fixture
def manager_client():
    yield from _role_client("manager")


@pytest.fixture
def nero_client():
    yield from _role_client("manager_nero")


@pytest.fixture
def staff_client():
    yield from _role_client("staff")


@pytest.fixture
def partner_client():
    """Бариста филиала (для тестов кабинета кофейни)."""
    yield from _role_client("staff")
