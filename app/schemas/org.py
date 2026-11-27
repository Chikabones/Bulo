"""Pydantic-схемы: сети, филиалы, аккаунты пользователей, списания."""
import re
from datetime import date

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models import NetworkKind, UserRole, WriteOffReason
from app.schemas.admin import normalize_kg_phone


def _strip(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v or None


# ----------------------------- Сети -----------------------------

class NetworkIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: NetworkKind = NetworkKind.CHAIN
    contact_person: str | None = Field(default=None, max_length=120)
    phone: str | None = None

    _clean = field_validator("name", "contact_person")(lambda cls, v: _strip(v))

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        return normalize_kg_phone(v) if _strip(v) else None


class ActiveIn(BaseModel):
    is_active: bool


# ----------------------------- Филиалы -----------------------------

class BranchIn(BaseModel):
    """
    Филиал. Управляющий сети заполняет название, адрес и телефон;
    руководство BULO может указать сеть и реквизиты для накладных.
    """

    name: str = Field(min_length=2, max_length=120)
    address: str = Field(min_length=5, max_length=255)
    phone: str
    network_id: int | None = Field(default=None, gt=0, description="Для управляющего сети игнорируется")
    legal_name: str | None = Field(default=None, max_length=200)
    delivery_notes: str | None = Field(default=None, max_length=255)
    contact_person: str | None = Field(default=None, max_length=120)
    route_order: int | None = Field(default=None, ge=0, le=999)

    _clean = field_validator("name", "address", "legal_name", "delivery_notes", "contact_person")(
        lambda cls, v: _strip(v))

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        return normalize_kg_phone(v)


# ----------------------------- Пользователи -----------------------------

class UserCreate(BaseModel):
    """Новый аккаунт. Пароль генерируется сервером и показывается один раз."""

    full_name: str = Field(min_length=2, max_length=120)
    role: UserRole
    login: str | None = Field(default=None, max_length=40, description="Пусто — сгенерировать")
    phone: str | None = None
    network_id: int | None = Field(default=None, gt=0)
    branch_id: int | None = Field(default=None, gt=0)

    _clean = field_validator("full_name")(lambda cls, v: _strip(v))

    @field_validator("login")
    @classmethod
    def check_login(cls, v: str | None) -> str | None:
        v = _strip(v)
        if v is None:
            return None
        v = v.lower()
        if not re.fullmatch(r"[a-z0-9_.-]{3,40}", v):
            raise ValueError("Логин: 3–40 латинских букв, цифр или символов _ . -")
        return v

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        return normalize_kg_phone(v) if _strip(v) else None


class UserUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = None

    _clean = field_validator("full_name")(lambda cls, v: _strip(v))

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        return normalize_kg_phone(v) if _strip(v) else None


# ----------------------------- Списания -----------------------------

class WriteOffItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=500)
    reason: WriteOffReason
    comment: str | None = Field(default=None, max_length=300)

    _clean = field_validator("comment")(lambda cls, v: _strip(v))


class WriteOffCreate(BaseModel):
    """Списания за смену: дата и одна или несколько строк."""

    write_off_date: date
    branch_id: int | None = Field(default=None, gt=0, description="Для управляющего сети — выбранный филиал")
    items: list[WriteOffItemIn] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def unique_lines(self):
        keys = [(i.product_id, i.reason) for i in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("Одна позиция с одной причиной указана дважды — объедините строки")
        return self
