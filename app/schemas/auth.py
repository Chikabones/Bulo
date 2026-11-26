"""Pydantic-схемы для авторизации."""
from pydantic import BaseModel, Field, field_validator


class LoginIn(BaseModel):
    """Данные формы входа. Валидация дублирует проверки на фронтенде."""

    login: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=4, max_length=128)

    @field_validator("login")
    @classmethod
    def normalize_login(cls, v: str) -> str:
        # Логин нечувствителен к регистру и пробелам по краям
        return v.strip().lower()


class LoginOut(BaseModel):
    ok: bool = True
    redirect: str
    full_name: str
