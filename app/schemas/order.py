"""Pydantic-схемы заказов партнёра."""
from datetime import date

from pydantic import BaseModel, Field, field_validator, model_validator


class OrderItemIn(BaseModel):
    """Позиция корзины: изделие и количество."""

    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1000, description="Количество, шт (кратно шагу заказа)")


class _OrderBody(BaseModel):
    comment: str | None = Field(default=None, max_length=500)
    items: list[OrderItemIn] = Field(min_length=1, max_length=50)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @model_validator(mode="after")
    def unique_products(self):
        ids = [i.product_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Одна и та же позиция указана в заказе несколько раз")
        return self


class OrderCreate(_OrderBody):
    """Новый заказ на дату доставки."""

    delivery_date: date
    branch_id: int | None = Field(default=None, gt=0, description="Филиал (для управляющего сети)")


class OrderUpdate(_OrderBody):
    """Изменение состава и комментария существующего заказа."""


class OrderCancel(BaseModel):
    reason: str | None = Field(default=None, max_length=255)
