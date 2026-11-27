"""
Окружение Alembic. Подключает метаданные всех моделей BULO,
чтобы команда `alembic revision --autogenerate` видела схему.
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.models  # noqa: F401 — регистрирует все таблицы в Base.metadata
from app.config import settings
from app.database import Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)

if config.config_file_name is not None and not config.attributes.get("skip_logging"):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# SQLite не умеет ALTER COLUMN — включаем «пакетный» режим (пересоздание таблицы)
_render_as_batch = settings.database_url.startswith("sqlite")


def run_migrations_offline() -> None:
    """Генерация SQL-скрипта без подключения к БД."""
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=_render_as_batch,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Применение миграций к реальной БД."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        if _render_as_batch:
            # SQLite пересоздаёт таблицы при изменении столбцов (DROP + RENAME). Чтобы удаление
            # «родительской» таблицы не каскадировало и не нарушало внешние ключи, на время
            # миграции проверку FK отключаем (на уровне драйвера — вне транзакции), а целостность
            # проверяем в самой миграции через PRAGMA foreign_key_check.
            connection.connection.driver_connection.execute("PRAGMA foreign_keys=OFF")
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=_render_as_batch,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
