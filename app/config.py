"""
Конфигурация приложения BULO.

Все настройки читаются из переменных окружения или файла .env
(см. .env.example). Благодаря pydantic-settings значения автоматически
валидируются и приводятся к нужным типам.
"""
import warnings
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Корень проекта (папка, где лежат app/, seed.py, requirements.txt)
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Типизированные настройки приложения."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Общие ---
    app_name: str = "BULO B2B"
    debug: bool = True

    # Секретный ключ для подписи cookie-сессий.
    # В продакшене ОБЯЗАТЕЛЬНО задать длинное случайное значение в .env
    secret_key: str = "dev-secret-change-me-in-production-bulo-2026"  # = DEFAULT_SECRET

    # --- База данных ---
    # SQLite по умолчанию; для PostgreSQL достаточно указать, например:
    # DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/bulo
    database_url: str = f"sqlite:///{(BASE_DIR / 'bulo.db').as_posix()}"

    # --- Бизнес-параметры (Кыргызстан, Бишкек) ---
    timezone: str = "Asia/Bishkek"          # UTC+6
    order_deadline: str = "22:00"           # приём заказов на завтра до 22:00
    currency_label: str = "сом"             # подпись валюты в интерфейсе
    currency_code: str = "KGS"              # ISO-код валюты для документов

    # Реквизиты цеха для документов (вымышленные, задаются в .env)
    supplier_name: str = "ОсОО «Кондитерский цех БУЛО»"
    supplier_address: str = "г. Бишкек, ул. Ахунбаева, 98"
    supplier_phone: str = "+996 555 000 777"

    # Время жизни сессии (в секундах) — 14 дней
    session_max_age: int = 60 * 60 * 24 * 14
    # Cookie сессии только по HTTPS — обязательно включить на сервере с сертификатом
    session_https_only: bool = False

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, v: str) -> str:
        """
        Облачные PostgreSQL (Render, Railway, Heroku) выдают адрес вида postgres://… или
        postgresql://… — SQLAlchemy понимает это как драйвер psycopg2, которого в проекте нет.
        Приводим к установленному драйверу psycopg 3; явно указанный драйвер не трогаем.
        """
        v = v.strip()
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def tz(self) -> ZoneInfo:
        """Объект часового пояса цеха."""
        return ZoneInfo(self.timezone)


DEFAULT_SECRET = "dev-secret-change-me-in-production-bulo-2026"


@lru_cache
def get_settings() -> Settings:
    """Возвращает единственный экземпляр настроек (кэшируется)."""
    s = Settings()
    # Защита от публикации с «учебным» ключом: в боевом режиме (DEBUG=false) нужен свой SECRET_KEY
    if not s.debug and (s.secret_key == DEFAULT_SECRET or len(s.secret_key) < 32):
        raise RuntimeError("Задайте в .env длинный случайный SECRET_KEY (минимум 32 символа) для DEBUG=false")
    if not s.debug and not s.session_https_only:
        # Не падаем (сайт можно проверить и по http в закрытой сети), но громко предупреждаем:
        # без Secure-флага cookie сессии может уйти по незашифрованному каналу.
        warnings.warn("DEBUG=false без SESSION_HTTPS_ONLY=true: на сервере с HTTPS включите SESSION_HTTPS_ONLY=true",
                      RuntimeWarning, stacklevel=2)
    return s


settings = get_settings()
