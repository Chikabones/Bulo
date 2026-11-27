"""
Миграции Alembic: база ПРЕДЫДУЩЕЙ версии (кофейни-«партнёры», роли admin/partner)
переводится на сети и филиалы без потери данных; схема после миграций совпадает с моделями.
"""
import sqlite3
import tempfile
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

import app.models  # noqa: F401
from app.config import BASE_DIR
from app.database import Base

OLD_REVISION = "6f1666317cd6"


def _cfg(url: str) -> Config:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.attributes["skip_logging"] = True
    return cfg


def _run(url: str, target: str, monkeypatch) -> None:
    from app import config
    monkeypatch.setattr(config.settings, "database_url", url)
    command.upgrade(_cfg(url), target)


def test_upgrade_old_database_keeps_data(monkeypatch):
    path = Path(tempfile.gettempdir()) / "bulo_migration_test.db"
    path.unlink(missing_ok=True)
    url = f"sqlite:///{path.as_posix()}"
    _run(url, OLD_REVISION, monkeypatch)

    # Данные «старой» версии: админ, кофейня с сотрудником, заказ
    c = sqlite3.connect(path)
    now = "2026-11-20 10:00:00"
    c.execute("INSERT INTO partners VALUES (1,'Кофейня Х',NULL,'г. Бишкек, ул. Ленина, 1',NULL,'Иван','+996555000001',NULL,1,1,?,?)",
              (now, now))
    c.execute("INSERT INTO users VALUES (1,'admin','h','admin','Админ',NULL,1,NULL,?)", (now,))
    c.execute("INSERT INTO users VALUES (2,'x','h','partner','Иван',1,1,NULL,?)", (now,))
    c.execute("INSERT INTO categories VALUES (1,'Синнабоны','cinnabons',0,'#F26A1B')")
    c.execute("INSERT INTO products VALUES (1,1,'Синнабон',NULL,120,1,1,150,NULL,1,0,0,?,?)", (now, now))
    c.execute("INSERT INTO orders VALUES (1,'BULO-261121-0001',1,2,'2026-11-21','delivered',NULL,4,600,NULL,?,?)", (now, now))
    c.execute("INSERT INTO order_items VALUES (1,1,1,'Синнабон',150,80,4,600)")
    c.commit()
    c.close()

    _run(url, "head", monkeypatch)

    c = sqlite3.connect(path)
    assert c.execute("SELECT name, kind FROM networks").fetchall() == [("Одиночные кофейни", "independent")]
    assert c.execute("SELECT id, network_id, name FROM branches").fetchall() == [(1, 1, "Кофейня Х")]
    assert c.execute("SELECT login, role, network_id, branch_id FROM users ORDER BY id").fetchall() == [
        ("admin", "director", None, None), ("x", "branch_staff", 1, 1)]
    assert c.execute("SELECT branch_id, total_amount FROM orders").fetchall() == [(1, 600)]
    assert c.execute("SELECT COUNT(*) FROM order_items").fetchone() == (1,)
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    c.close()

    # Схема после миграций совпадает с моделями
    engine = create_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diff == [], diff
    path.unlink(missing_ok=True)
