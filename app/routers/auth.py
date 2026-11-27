"""
Авторизация: страница входа, JSON-вход, выход.

Регистрации нет: аккаунты создаёт руководство BULO (или управляющий сети — для своих бариста).
Вход выполняется через JSON API (/api/auth/login) — страница не перезагружается.
Защита от подбора пароля: после 5 неудачных попыток вход по логину блокируется на 10 минут.
"""
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import SESSION_USER_KEY, access_problem, get_optional_user, home_url_for
from app.core.security import hash_password, verify_password
from app.database import get_db
from app.models import User
from app.models.base import utcnow
from app.schemas.auth import LoginIn, LoginOut
from app.templating import templates

router = APIRouter(tags=["Авторизация"])

# Хэш-«пустышка»: проверяем его, когда логин не найден, чтобы время ответа не отличалось
_DUMMY_HASH = hash_password("bulo-dummy-password")

# ---------- Ограничение попыток входа (в памяти процесса) ----------
MAX_FAILURES = 5
LOCK_SECONDS = 10 * 60
_failures: dict[str, deque] = defaultdict(deque)


def _throttle_key(request: Request, login: str) -> str:
    ip = request.client.host if request.client else "?"
    return f"{ip}|{login}"


def _locked_for(key: str) -> int:
    """Сколько секунд ещё действует блокировка (0 — можно пробовать)."""
    now = time.monotonic()
    attempts = _failures[key]
    while attempts and now - attempts[0] > LOCK_SECONDS:
        attempts.popleft()
    if len(attempts) >= MAX_FAILURES:
        return int(LOCK_SECONDS - (now - attempts[0])) + 1
    return 0


def reset_login_throttle() -> None:
    """Сброс счётчиков (используется в тестах)."""
    _failures.clear()


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:  # уже вошёл — сразу в свой кабинет
        return RedirectResponse(home_url_for(user), status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "auth/login.html")


@router.post("/api/auth/login", response_model=LoginOut)
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    """Проверяет логин/пароль и открывает сессию."""
    key = _throttle_key(request, data.login)
    if wait := _locked_for(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Слишком много неудачных попыток. Попробуйте через {wait // 60 + 1} мин.")

    user = db.scalar(select(User).where(User.login == data.login))
    # Одинаковое сообщение (и одинаковое время ответа) для «нет логина» и «неверный пароль»
    password_hash = user.password_hash if user else _DUMMY_HASH
    if not verify_password(data.password, password_hash) or user is None:
        _failures[key].append(time.monotonic())
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")

    if problem := access_problem(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, problem)

    _failures.pop(key, None)
    request.session.clear()  # защита от фиксации сессии
    request.session[SESSION_USER_KEY] = user.id
    user.last_login_at = utcnow()
    db.commit()
    return LoginOut(redirect=home_url_for(user), full_name=user.full_name)


@router.post("/logout", include_in_schema=False)
@router.get("/logout", include_in_schema=False)
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status.HTTP_303_SEE_OTHER)
