"""
Готовность к боевому запуску: проверки конфигурации и безопасный старт базы на сервере.
"""
import sys

import pytest
from sqlalchemy import select

import seed
from app import config
from app.models import Category, User, UserRole
from tests.conftest import login


def _settings(monkeypatch, **env):
    for k in ("DEBUG", "SECRET_KEY", "SESSION_HTTPS_ONLY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    try:
        return config.get_settings()
    finally:
        config.get_settings.cache_clear()


def test_prod_requires_own_secret_key(monkeypatch):
    with pytest.raises(RuntimeError):
        _settings(monkeypatch, DEBUG="false")
    with pytest.raises(RuntimeError):
        _settings(monkeypatch, DEBUG="false", SECRET_KEY="short")


def test_prod_warns_without_https_only(monkeypatch):
    key = "x" * 48
    with pytest.warns(RuntimeWarning, match="SESSION_HTTPS_ONLY"):
        _settings(monkeypatch, DEBUG="false", SECRET_KEY=key)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        s = _settings(monkeypatch, DEBUG="false", SECRET_KEY=key, SESSION_HTTPS_ONLY="true")
    assert s.session_https_only is True and s.debug is False


def test_timezone_is_bishkek():
    assert config.settings.timezone == "Asia/Bishkek" and config.settings.order_deadline == "22:00"


def test_demo_seed_and_reset_refused_when_debug_off(monkeypatch):
    monkeypatch.setattr(seed.settings, "debug", False)
    for argv in (["seed.py"], ["seed.py", "--reset"]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit, match="DEBUG=false"):
            seed.main()


def test_bootstrap_creates_only_director_with_random_password(db):
    users_before = db.query(User).count()
    cats_before = db.query(Category).count()
    password = seed.bootstrap_production(db, "Boss_Prod", "Айбек Осмонов")
    assert len(password) == 14 and password != "director2026"
    u = db.scalar(select(User).where(User.login == "boss_prod"))
    assert u.role == UserRole.DIRECTOR and u.network_id is None
    assert db.query(User).count() == users_before + 1                 # никаких демо-аккаунтов
    assert db.query(Category).count() == cats_before                  # справочники не дублируются
    c = login("boss_prod", password)
    assert c.get("/api/admin/tomorrow").status_code == 200
    c.close()
    with pytest.raises(ValueError, match="занят"):
        seed.bootstrap_production(db, "boss_prod", "Кто-то Ещё")
    with pytest.raises(ValueError):
        seed.bootstrap_production(db, "x", "Имя")
