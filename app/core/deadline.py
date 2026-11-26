"""
Логика дедлайна приёма заказов (единая точка истины для всего проекта).

Правило: заказ с доставкой на дату D принимается до 22:00 (по Бишкеку)
предыдущего дня, т.е. до (D − 1) 22:00 Asia/Bishkek.
Фронтенд лишь показывает таймер; решение всегда принимает сервер.
"""
from datetime import date, datetime, time, timedelta

from app.config import settings


def now_local() -> datetime:
    """Текущее время в часовом поясе цеха (Asia/Bishkek)."""
    return datetime.now(settings.tz)


def deadline_time() -> time:
    """Время закрытия приёма заявок из настроек (по умолчанию 22:00)."""
    hours, minutes = settings.order_deadline.split(":")
    return time(int(hours), int(minutes))


def deadline_for(delivery_date: date) -> datetime:
    """Момент закрытия приёма заказов на указанную дату доставки."""
    return datetime.combine(delivery_date - timedelta(days=1), deadline_time(), tzinfo=settings.tz)


def is_order_open(delivery_date: date, now: datetime | None = None) -> bool:
    """Можно ли ещё создать / изменить заказ на эту дату."""
    now = now or now_local()
    return now < deadline_for(delivery_date)


def nearest_open_date(now: datetime | None = None) -> date:
    """Ближайшая дата доставки, на которую ещё открыт приём (завтра или послезавтра)."""
    now = now or now_local()
    candidate = now.date() + timedelta(days=1)
    while not is_order_open(candidate, now):
        candidate += timedelta(days=1)
    return candidate


def seconds_left(delivery_date: date, now: datetime | None = None) -> int:
    """Сколько секунд осталось до дедлайна (0, если уже закрыт)."""
    now = now or now_local()
    return max(0, int((deadline_for(delivery_date) - now).total_seconds()))
