"""
Зависимости FastAPI для аутентификации и разграничения прав по ролям.

Идентификатор пользователя хранится в подписанной cookie-сессии
(SessionMiddleware + itsdangerous): подделать его без SECRET_KEY нельзя.

Использование в роутерах:
    @router.get("/admin/...")
    def view(user: User = Depends(require_admin)): ...
"""
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserRole

SESSION_USER_KEY = "uid"


class LoginRequired(Exception):
    """Пользователь не вошёл в систему — для HTML-страниц делаем редирект на /login."""


def _wants_html(request: Request) -> bool:
    """HTML-страница или JSON API? (От этого зависит формат ответа об ошибке.)"""
    return not request.url.path.startswith("/api/")


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Текущий пользователь или None, если не вошёл / заблокирован."""
    user_id = request.session.get(SESSION_USER_KEY)
    if not user_id:
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        request.session.clear()
        return None
    # Блокировка кофейни автоматически отключает всех её сотрудников
    if user.is_partner and (user.partner is None or not user.partner.is_active):
        request.session.clear()
        return None
    return user


def get_current_user(request: Request, user: User | None = Depends(get_optional_user)) -> User:
    """Обязательная аутентификация."""
    if user is None:
        if _wants_html(request):
            raise LoginRequired()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется вход в систему")
    return user


def require_role(role: UserRole):
    """Фабрика зависимостей: пропускает только пользователей с указанной ролью."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role != role:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав для этого раздела")
        return user

    return checker


require_admin = require_role(UserRole.ADMIN)
require_partner = require_role(UserRole.PARTNER)
