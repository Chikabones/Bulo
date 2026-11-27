"""
Форматирование значений для интерфейса и документов.
Регистрируются как фильтры Jinja2: {{ order.total_amount|money }}.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from app.config import settings

_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
           "августа", "сентября", "октября", "ноября", "декабря"]
_WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
_NBSP = " "  # неразрывный пробел: «12 450 сом» не разорвётся на строки


def number(value, decimals: int = 0) -> str:
    """12450.5 → «12 450» (разделитель разрядов — неразрывный пробел)."""
    if value is None:
        return "—"
    quant = Decimal(1).scaleb(-decimals) if decimals else Decimal(1)
    d = Decimal(str(value)).quantize(quant, rounding=ROUND_HALF_UP)
    text = f"{d:,.{decimals}f}".replace(",", _NBSP).replace(".", ",")
    return text


def money(value, decimals: int = 0) -> str:
    """Денежная сумма в сомах: «12 450 сом»."""
    return f"{number(value, decimals)}{_NBSP}{settings.currency_label}"


def date_human(value: date | datetime | None) -> str:
    """2026-11-28 → «28 ноября»."""
    if value is None:
        return "—"
    return f"{value.day} {_MONTHS[value.month - 1]}"


def date_full(value: date | None) -> str:
    """2026-11-28 → «Сб, 28 ноября 2026»."""
    if value is None:
        return "—"
    return f"{_WEEKDAYS[value.weekday()]}, {value.day} {_MONTHS[value.month - 1]} {value.year}"


def datetime_local(value: datetime | None) -> str:
    """Время из UTC в Бишкек: «28.11.2026 21:45»."""
    if value is None:
        return "—"
    if value.tzinfo is None:  # SQLite может вернуть «наивное» время — оно в UTC
        from datetime import timezone
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M")


def local_date(value: datetime | None) -> date | None:
    """Дата по Бишкеку для момента времени из БД (SQLite отдаёт «наивное» время в UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        from datetime import timezone
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(settings.tz).date()


def phone(value: str | None) -> str:
    """+996555123456 → «+996 555 123 456»."""
    if not value:
        return "—"
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) == 12 and digits.startswith("996"):
        return f"+996 {digits[3:6]} {digits[6:9]} {digits[9:]}"
    return value


JINJA_FILTERS = {
    "number": number,
    "money": money,
    "date_human": date_human,
    "date_full": date_full,
    "dt": datetime_local,
    "phone": phone,
}
