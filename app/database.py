"""
Подключение к базе данных через SQLAlchemy 2.0.

- engine        — пул соединений с БД;
- SessionLocal  — фабрика сессий (одна сессия на один HTTP-запрос);
- Base          — базовый класс для всех ORM-моделей;
- get_db()      — FastAPI-зависимость, выдающая сессию и закрывающая её.
"""
from collections.abc import Generator

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

# Единые правила именования ограничений — нужны Alembic, чтобы миграции
# одинаково работали в SQLite и PostgreSQL.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Базовый класс всех моделей."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_is_sqlite = settings.database_url.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    # SQLite по умолчанию запрещает использовать соединение из разных потоков,
    # а FastAPI обрабатывает запросы в пуле потоков — снимаем ограничение.
    connect_args={"check_same_thread": False} if _is_sqlite else {},
    echo=False,
)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record) -> None:
    """Включаем внешние ключи и WAL-журнал для SQLite."""
    if _is_sqlite and dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")   # иначе FK не проверяются
        cursor.execute("PRAGMA journal_mode=WAL")  # параллельное чтение/запись
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """Зависимость FastAPI: открывает сессию на время запроса."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
