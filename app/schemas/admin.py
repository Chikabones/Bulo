"""Pydantic-схемы раздела администратора: продукция, сырьё, ТТК, партнёры."""
import re
from datetime import date as date_type
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models import IngredientUnit


def _strip(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


# ----------------------------- Продукция -----------------------------

class ProductIn(BaseModel):
    """Создание / редактирование позиции каталога."""

    name: str = Field(min_length=2, max_length=120)
    category_id: int = Field(gt=0)
    description: str | None = Field(default=None, max_length=1000)
    weight_g: int = Field(gt=0, le=5000, description="Вес одного изделия, г")
    order_step: int = Field(ge=1, le=100, description="Кратность заказа, шт")
    min_qty: int = Field(ge=1, le=1000, description="Минимальная партия, шт")
    wholesale_price: Decimal = Field(gt=0, le=100000, max_digits=12, decimal_places=2)
    is_available: bool = True

    _clean = field_validator("description")(lambda cls, v: _strip(v))

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return " ".join(v.split())

    @model_validator(mode="after")
    def min_qty_matches_step(self):
        # Иначе минимальную партию нельзя набрать кнопками «+» с заданным шагом
        if self.min_qty < self.order_step or self.min_qty % self.order_step:
            raise ValueError("Минимальная партия должна быть не меньше шага заказа и кратна ему")
        return self


class AvailabilityIn(BaseModel):
    is_available: bool


# ----------------------------- Сырьё -----------------------------

class IngredientIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    unit: IngredientUnit
    price_per_unit: Decimal = Field(ge=0, le=1_000_000, max_digits=12, decimal_places=2)
    stock_qty: Decimal = Field(default=Decimal("0"), ge=0, le=1_000_000, max_digits=12, decimal_places=3)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return " ".join(v.split())


class IngredientPatch(BaseModel):
    """Быстрое изменение цены или остатка прямо в таблице."""

    price_per_unit: Decimal | None = Field(default=None, ge=0, le=1_000_000, max_digits=12, decimal_places=2)
    stock_qty: Decimal | None = Field(default=None, ge=0, le=1_000_000, max_digits=12, decimal_places=3)


# ----------------------------- ТТК -----------------------------

class TechCardItemIn(BaseModel):
    ingredient_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, le=100_000, max_digits=10, decimal_places=3,
                              description="Количество в г / мл / шт на весь выход")


class TechCardIn(BaseModel):
    output_qty: int = Field(ge=1, le=1000, description="Выход: на сколько изделий рассчитан рецепт")
    waste_percent: Decimal = Field(ge=0, le=50, max_digits=5, decimal_places=2)
    process_notes: str | None = Field(default=None, max_length=2000)
    items: list[TechCardItemIn] = Field(min_length=1, max_length=40)

    _clean = field_validator("process_notes")(lambda cls, v: _strip(v))

    @model_validator(mode="after")
    def unique_ingredients(self):
        ids = [i.ingredient_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Ингредиент указан в рецепте несколько раз — объедините строки")
        return self


# ----------------------------- Партнёры -----------------------------

_PHONE_DIGITS = re.compile(r"\D")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_kg_phone(v: str) -> str:
    """
    Приводит кыргызский номер к формату +996XXXXXXXXX.
    Принимает «+996 555 123 456», «0555 123 456», «555123456».
    """
    digits = _PHONE_DIGITS.sub("", v or "")
    if digits.startswith("996"):
        digits = digits[3:]
    elif digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 9:
        raise ValueError("Телефон в формате +996 XXX XXX XXX")
    return "+996" + digits


class PartnerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    legal_name: str | None = Field(default=None, max_length=200)
    address: str = Field(min_length=5, max_length=255)
    delivery_notes: str | None = Field(default=None, max_length=255)
    contact_person: str = Field(min_length=2, max_length=120)
    phone: str
    email: str | None = Field(default=None, max_length=120)
    route_order: int = Field(default=0, ge=0, le=999)

    _clean = field_validator("legal_name", "delivery_notes", "email")(lambda cls, v: _strip(v))

    @field_validator("name", "address", "contact_person")
    @classmethod
    def squash(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        return normalize_kg_phone(v)

    @model_validator(mode="after")
    def check_email(self):
        if self.email and not _EMAIL.match(self.email):
            raise ValueError("Некорректный e-mail")
        return self


class PartnerCreate(PartnerIn):
    login: str | None = Field(default=None, max_length=40, description="Пусто — сгенерировать из названия")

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


class PartnerStatusIn(BaseModel):
    is_active: bool


# ----------------------------- Производство и закупка -----------------------------

class BulkStatusIn(BaseModel):
    """Массовая смена статуса заказов на дату доставки."""

    date: date_type
    to_status: str
    order_ids: list[int] | None = Field(default=None, max_length=500)


class OrderStatusIn(BaseModel):
    to_status: str
    note: str | None = Field(default=None, max_length=255)


class ShiftIn(BaseModel):
    date: date_type
    closed: bool


class ProcurementIn(BaseModel):
    """Параметры калькулятора закупки."""

    date: date_type
    safety_percent: Decimal = Field(default=Decimal("5"), ge=0, le=50, max_digits=5, decimal_places=2)
    stock: dict[int, Decimal] = Field(default_factory=dict, description="Остатки, введённые вручную: id → кол-во")

    @field_validator("stock")
    @classmethod
    def non_negative(cls, v: dict[int, Decimal]) -> dict[int, Decimal]:
        if any(q < 0 for q in v.values()):
            raise ValueError("Остаток не может быть отрицательным")
        return v


class StockItemIn(BaseModel):
    id: int = Field(gt=0)
    stock_qty: Decimal = Field(ge=0, le=1_000_000, max_digits=12, decimal_places=3)


class StockBulkIn(BaseModel):
    items: list[StockItemIn] = Field(min_length=1, max_length=200)
