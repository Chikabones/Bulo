"""
Общие фикстуры тестов. Тесты работают на ОТДЕЛЬНОЙ временной базе SQLite,
которая создаётся миграциями и заполняется seed-данными — рабочая bulo.db не трогается.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Путь к временной БД задаём ДО импорта приложения (engine создаётся при импорте)
_TMP_DB = Path(tempfile.gettempdir()) / "bulo_test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB.as_posix()}"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import seed  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    """Один раз на прогон: чистая схема + демо-данные."""
    seed.reset_database()
    seed.run_migrations()
    with SessionLocal() as db:
        seed.seed(db)
    yield
    seed.reset_database()


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    """Анонимный HTTP-клиент (новый cookie-jar на каждый тест)."""
    with TestClient(app, follow_redirects=False) as c:
        yield c


def _login(client: TestClient, login: str, password: str) -> TestClient:
    r = client.post("/api/auth/login", json={"login": login, "password": password})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def admin_client():
    """Клиент с сессией администратора (свой cookie-jar)."""
    with TestClient(app, follow_redirects=False) as c:
        yield _login(c, seed.ADMIN_LOGIN, seed.ADMIN_PASSWORD)


@pytest.fixture
def partner_client():
    """Клиент с сессией сотрудника «Арча Coffee» (свой cookie-jar)."""
    login, password = seed.PARTNERS[0][0], seed.PARTNERS[0][1]
    with TestClient(app, follow_redirects=False) as c:
        yield _login(c, login, password)
