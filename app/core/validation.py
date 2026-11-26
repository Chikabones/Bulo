"""
Перевод ошибок валидации Pydantic на русский язык.
Пользователь видит в уведомлении «Цена: должно быть больше 0»,
а не «Input should be greater than 0».
"""

# Человекочитаемые названия полей форм
FIELD_LABELS = {
    "login": "Логин", "password": "Пароль", "name": "Название", "category_id": "Категория",
    "description": "Описание", "weight_g": "Вес", "order_step": "Шаг заказа", "min_qty": "Минимальная партия",
    "wholesale_price": "Цена", "unit": "Единица измерения", "price_per_unit": "Цена за единицу",
    "stock_qty": "Остаток", "output_qty": "Выход", "waste_percent": "Потери", "quantity": "Количество",
    "ingredient_id": "Ингредиент", "items": "Позиции", "legal_name": "Юрлицо", "address": "Адрес",
    "delivery_notes": "Примечание для курьера", "contact_person": "Контактное лицо", "phone": "Телефон",
    "email": "E-mail", "route_order": "Порядок в маршруте", "delivery_date": "Дата доставки",
    "comment": "Комментарий", "date_from": "Дата «с»", "date_to": "Дата «по»", "status": "Статус",
    "product_id": "Позиция",
}


def humanize_error(e: dict) -> str:
    """Одна ошибка Pydantic → понятная фраза."""
    t, ctx = e.get("type", ""), e.get("ctx") or {}
    if t == "value_error":  # наши собственные ValueError из валидаторов
        return str(ctx.get("error", e.get("msg", ""))).removeprefix("Value error, ")
    templates = {
        "missing": "обязательное поле",
        "greater_than": "должно быть больше {gt}",
        "greater_than_equal": "должно быть не меньше {ge}",
        "less_than": "должно быть меньше {lt}",
        "less_than_equal": "должно быть не больше {le}",
        "string_too_short": "слишком короткое значение (минимум {min_length} симв.)",
        "string_too_long": "слишком длинное значение (максимум {max_length} симв.)",
        "too_short": "нужно указать хотя бы {min_length}",
        "too_long": "слишком много элементов (максимум {max_length})",
        "int_parsing": "нужно целое число", "int_from_float": "нужно целое число",
        "decimal_parsing": "нужно число", "float_parsing": "нужно число",
        "decimal_max_places": "не больше {decimal_places} знаков после запятой",
        "decimal_max_digits": "слишком большое число",
        "date_from_datetime_parsing": "некорректная дата", "date_parsing": "некорректная дата",
        "enum": "недопустимое значение", "bool_parsing": "нужно да/нет",
    }
    tpl = templates.get(t)
    if tpl:
        try:
            return tpl.format(**ctx)
        except (KeyError, IndexError):
            return tpl
    return e.get("msg", "некорректное значение")
