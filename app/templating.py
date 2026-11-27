"""Настройка шаблонизатора Jinja2: фильтры форматирования и глобальные переменные."""
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, settings
from app.core.formatting import JINJA_FILTERS
from app.models import ORDER_STATUS_LABELS

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))

# Фильтры: {{ value|money }}, {{ date|date_full }} ...
templates.env.filters.update(JINJA_FILTERS)

# Глобальные переменные, доступные в любом шаблоне
templates.env.globals.update(
    app_name=settings.app_name,
    currency=settings.currency_label,
    status_labels=ORDER_STATUS_LABELS,
    asset_version="20",  # меняем при обновлении статики, чтобы сбросить кэш браузера
)
