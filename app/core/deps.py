"""
Аутентификация и разграничение прав (зависимости FastAPI).

Идентификатор пользователя хранится в подписанной cookie-сессии (itsdangerous):
подделать его без SECRET_KEY нельзя. Публичных страниц и API нет — всё, кроме
страницы входа, статики и /health, требует входа.

Группы ролей:
    require_management — гендиректор и заместитель;
    require_staff      — цех + руководство;
    require_client     — кофейни: управляющий сети и сотрудник филиала.

Пример:
    @router.get("/admin/networks")
    def view(user: User = Depends(require_management)): ...
"""
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CLIENT_ROLES, MANAGEMENT_ROLES, STAFF_ROLES, User, UserRole

SESSION_USER_KEY = "uid"


class LoginRequired(Exception):
    """Пользователь не вошёл в систему — для HTML-страниц делаем редирект на /login."""


def _wants_html(request: Request) -> bool:
    """HTML-страница или JSON API? (От этого зависит формат ответа об ошибке.)"""
    return not request.url.path.startswith("/api/")


def access_problem(user: User) -> str | None:
    """
    Почему пользователь не может работать (None — всё в порядке).
    Используется и при входе, и при каждом запросе: блокировка действует сразу.
    """
    if not user.is_active:
        return "Аккаунт отключён. Обратитесь к руководству BULO"
    if user.role in CLIENT_ROLES:
        if user.network is None or not user.network.is_active:
            return "Доступ сети приостановлен. Свяжитесь с менеджером BULO"
        if user.role == UserRole.BRANCH_STAFF and (user.branch is None or not user.branch.is_active):
            return "Филиал отключён. Обратитесь к управляющему сети"
    return None


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Текущий пользователь или None, если не вошёл / заблокирован."""
    user_id = request.session.get(SESSION_USER_KEY)
    if not user_id:
        return None
    user = db.get(User, user_id)
    if user is None or access_problem(user):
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


def require_roles(*roles: str):
    """Фабрика зависимостей: пропускает только пользователей с одной из указанных ролей."""
    allowed = frozenset(roles)

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав для этого раздела")
        return user

    return checker


require_management = require_roles(*MANAGEMENT_ROLES)
require_staff = require_roles(*STAFF_ROLES)
require_client = require_roles(*CLIENT_ROLES)
require_manager = require_roles(UserRole.NETWORK_MANAGER)


def home_url_for(user: User) -> str:
    """Стартовая страница по роли."""
    if user.role in MANAGEMENT_ROLES:
        return "/admin"
    if user.role == UserRole.WORKSHOP:
        return "/admin/production"
    return "/app"
