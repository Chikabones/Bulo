"""Общая ошибка бизнес-логики: сообщение показывается пользователю как есть."""


class ServiceError(Exception):
    """Нарушение бизнес-правила (валидация, конфликт, «не найдено»)."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def name_taken(db, model, name: str, exclude_id: int | None = None, extra=()) -> bool:
    """
    Есть ли запись с таким же названием без учёта регистра.
    Сравнение делаем в Python (casefold), т.к. lower() в SQLite не работает с кириллицей.
    """
    from sqlalchemy import select
    q = select(model.id, model.name).where(*extra)
    target = " ".join(name.split()).casefold()
    return any(i != exclude_id and " ".join(n.split()).casefold() == target for i, n in db.execute(q))
