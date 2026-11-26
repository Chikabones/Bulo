"""
Авторизация: страница входа, JSON-вход, выход.

Вход выполняется через JSON API (/api/auth/login) — страница не
перезагружается, ошибки показываются всплывающим уведомлением.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import SESSION_USER_KEY, get_optional_user
from app.core.security import hash_password, verify_password
from app.database import get_db
from app.models import User
from app.models.base import utcnow
from app.schemas.auth import LoginIn, LoginOut
from app.templating import templates

router = APIRouter(tags=["Авторизация"])

# Хэш-«пустышка»: проверяем его, когда логин не найден, чтобы время ответа не отличалось
_DUMMY_HASH = hash_password("bulo-dummy-password")


def home_url_for(user: User) -> str:
    """Стартовая страница в зависимости от роли."""
    return "/admin" if user.is_admin else "/partner"


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:  # уже вошёл — сразу в свой кабинет
        return RedirectResponse(home_url_for(user), status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "auth/login.html")


@router.post("/api/auth/login", response_model=LoginOut)
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    """Проверяет логин/пароль и открывает сессию."""
    user = db.scalar(select(User).where(User.login == data.login))

    # Одинаковое сообщение (и одинаковое время ответа) для «нет логина»
    # и «неверный пароль» — чтобы нельзя было узнать существующие логины.
    password_hash = user.password_hash if user else _DUMMY_HASH
    if not verify_password(data.password, password_hash) or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")

    if not user.is_active or (user.is_partner and not (user.partner and user.partner.is_active)):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Аккаунт заблокирован. Свяжитесь с менеджером BULO",
        )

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
