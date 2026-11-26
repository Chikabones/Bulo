"""
Наполнение базы демо-данными BULO (Бишкек).

    python seed.py          — применить миграции и заполнить БД, если она пустая
    python seed.py --reset  — удалить все данные и заполнить заново

Создаётся:
  • администратор цеха BULO;
  • 4 кофейни-партнёра в Бишкеке (с аккаунтами сотрудников);
  • 5 категорий, 12 видов сырья, 8 позиций выпечки с заполненными ТТК;
  • история заказов за последние 7 дней (+ сегодня) и заказы на завтра.

Все кофейни, люди и телефоны вымышлены.
Даты считаются относительно текущего дня по Бишкеку, поэтому демо
всегда выглядит «живым», в какой бы день его ни запустили.
"""
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import BASE_DIR, settings
from app.core.deadline import deadline_for, now_local
from app.core.security import hash_password
from app.database import Base, SessionLocal, engine
from app.models import (
    AppSetting,
    Category,
    Ingredient,
    Order,
    OrderItem,
    OrderStatus,
    OrderStatusHistory,
    Partner,
    Product,
    ProductionShift,
    TechCard,
    TechCardItem,
    User,
    UserRole,
)
from app.services.costing_service import unit_cost

D = Decimal

# Демо-учётные данные. В реальной эксплуатации пароли выдаются генератором
# (app/core/security.generate_password) и показываются администратору один раз.
ADMIN_LOGIN, ADMIN_PASSWORD = "admin", "bulo2026"

PARTNERS = [
    # login, пароль, название, юрлицо, адрес, примечание, контакт, телефон, email, порядок маршрута
    ("archa", "archa2026", "Арча Coffee", "ОсОО «Арча Кофе»",
     "г. Бишкек, пр. Чуй, 147", "Вход со стороны двора, звонить на ресепшн",
     "Айгерим Садыкова", "+996555123450", "hello@archa-coffee.kg", 1),
    ("too", "too2026", "Кофейня «Тоо»", "ИП Абдыкадыров Н. Т.",
     "г. Бишкек, ул. Киевская, 95", "Привозить до 07:30, служебный вход",
     "Нурлан Абдыкадыров", "+996700234561", "too.coffee@mail.kg", 2),
    ("brewbake", "brew2026", "Brew & Bake Асанбай", "ОсОО «Брю энд Бейк»",
     "г. Бишкек, мкр. Асанбай, 12/1", "Парковка у шлагбаума, 5 минут бесплатно",
     "Елена Ким", "+996772345672", "asanbay@brewbake.kg", 4),
    ("samal", "samal2026", "Кофейня «Самал»", "ИП Осмонов Б. К.",
     "г. Бишкек, бул. Эркиндик, 35", "Оставить у бариста, вход с бульвара",
     "Бакыт Осмонов", "+996557456783", None, 3),
]

CATEGORIES = [
    # slug, название, цвет заглушки
    ("cinnabons", "Синнабоны", "#E07A2E"),
    ("croissants", "Круассаны", "#E9A800"),
    ("puffs", "Слойки", "#F26A1B"),
    ("tarts", "Тарты", "#9A5B34"),
    ("seasonal", "Сезонное", "#C9452B"),
]

# Сырьё: название, единица закупки, цена за единицу (сом), остаток на складе
INGREDIENTS = [
    # Остатки подобраны так, чтобы на ночную смену часть сырья нужно было докупить
    ("Мука пшеничная в/с", "kg", "55", "6"),
    ("Масло сливочное 82,5%", "kg", "850", "2.5"),
    ("Сахар тростниковый", "kg", "180", "0.8"),
    ("Сахар белый", "kg", "85", "2"),
    ("Корица молотая", "kg", "1200", "0.15"),
    ("Сыр творожный (крем-чиз)", "kg", "950", "1.2"),
    ("Молоко 3,2%", "l", "85", "3"),
    ("Яйцо куриное С0", "pcs", "13", "30"),
    ("Дрожжи сухие", "kg", "900", "0.25"),
    ("Сливки 33%", "l", "520", "0.5"),
    ("Шоколад тёмный 54%", "kg", "1400", "0.6"),
    ("Вишня замороженная", "kg", "450", "0.5"),
]

# Продукция: категория, название, описание, вес г, шаг, мин. партия, цена (сом),
#            ТТК: (выход шт, потери %, [(ингредиент, г/мл/шт), ...])
PRODUCTS = [
    ("cinnabons", "Синнабон классический",
     "Сдобная булочка с корицей и тростниковым сахаром, крем из творожного сыра.", 120, 1, 4, "150",
     (1, "3", [("Мука пшеничная в/с", 85), ("Масло сливочное 82,5%", 25), ("Сахар тростниковый", 30),
               ("Корица молотая", 5), ("Сыр творожный (крем-чиз)", 40), ("Молоко 3,2%", 35),
               ("Яйцо куриное С0", "0.3"), ("Дрожжи сухие", 2)])),
    ("cinnabons", "Синнабон шоколадный",
     "Синнабон с какао-начинкой и ганашем из тёмного шоколада 54%.", 130, 1, 4, "170",
     (1, "3", [("Мука пшеничная в/с", 85), ("Масло сливочное 82,5%", 25), ("Сахар тростниковый", 20),
               ("Шоколад тёмный 54%", 25), ("Сливки 33%", 15), ("Молоко 3,2%", 35),
               ("Яйцо куриное С0", "0.3"), ("Дрожжи сухие", 2)])),
    ("croissants", "Круассан классический",
     "Слоёное дрожжевое тесто на сливочном масле 82,5%, 27 слоёв.", 70, 5, 10, "95",
     (10, "5", [("Мука пшеничная в/с", 400), ("Масло сливочное 82,5%", 250), ("Сахар белый", 45),
                ("Молоко 3,2%", 180), ("Яйцо куриное С0", 2), ("Дрожжи сухие", 10)])),
    ("croissants", "Круассан с шоколадом",
     "Классический круассан с двумя палочками тёмного шоколада внутри.", 85, 5, 10, "120",
     (10, "5", [("Мука пшеничная в/с", 400), ("Масло сливочное 82,5%", 250), ("Сахар белый", 45),
                ("Молоко 3,2%", 180), ("Яйцо куриное С0", 2), ("Дрожжи сухие", 10),
                ("Шоколад тёмный 54%", 150)])),
    ("puffs", "Слойка с вишней",
     "Хрустящая слойка с вишнёвой начинкой и сахарной глазурью.", 90, 5, 5, "90",
     (1, "4", [("Мука пшеничная в/с", 45), ("Масло сливочное 82,5%", 25), ("Вишня замороженная", 35),
               ("Сахар белый", 12), ("Яйцо куриное С0", "0.1")])),
    ("puffs", "Слойка с творожным сыром",
     "Слоёный конверт с нежным кремом из творожного сыра и ванилью.", 95, 5, 5, "95",
     (1, "4", [("Мука пшеничная в/с", 45), ("Масло сливочное 82,5%", 25), ("Сыр творожный (крем-чиз)", 30),
               ("Сахар белый", 10), ("Яйцо куриное С0", "0.15")])),
    ("tarts", "Тарт шоколадный",
     "Песочная корзинка, шоколадный ганаш, морская соль.", 110, 2, 4, "180",
     (1, "2", [("Мука пшеничная в/с", 35), ("Масло сливочное 82,5%", 22), ("Сахар белый", 15),
               ("Яйцо куриное С0", "0.3"), ("Шоколад тёмный 54%", 30), ("Сливки 33%", 30)])),
    ("seasonal", "Синнабон «Зимняя вишня»",
     "Сезонный синнабон с вишней, корицей и сливочным крем-чизом. Только до конца зимы.", 135, 1, 4, "190",
     (1, "3", [("Мука пшеничная в/с", 85), ("Масло сливочное 82,5%", 25), ("Сахар тростниковый", 25),
               ("Корица молотая", 4), ("Вишня замороженная", 30), ("Сыр творожный (крем-чиз)", 35),
               ("Молоко 3,2%", 35), ("Яйцо куриное С0", "0.3"), ("Дрожжи сухие", 2)])),
]

# Типичный «профиль» заказа каждой кофейни: {название изделия: базовое количество}
ORDER_PROFILES = {
    "archa": {"Синнабон классический": 16, "Синнабон шоколадный": 8, "Круассан классический": 20,
              "Круассан с шоколадом": 10, "Синнабон «Зимняя вишня»": 6},
    "too": {"Круассан классический": 15, "Слойка с вишней": 10, "Слойка с творожным сыром": 10,
            "Синнабон классический": 8},
    "brewbake": {"Синнабон классический": 12, "Тарт шоколадный": 6, "Круассан с шоколадом": 10,
                 "Слойка с творожным сыром": 5, "Синнабон «Зимняя вишня»": 4},
    "samal": {"Круассан классический": 10, "Синнабон шоколадный": 6, "Слойка с вишней": 5, "Тарт шоколадный": 4},
}

COMMENTS = [None, None, None, "Привезти до 07:30, вход со двора", "Пожалуйста, упаковать синнабоны отдельно",
            "Курьеру позвонить за 10 минут", None, "Сегодня у нас мероприятие — нужно к 07:00"]


# ----------------------------------------------------------------------------

def run_migrations() -> None:
    """Применяет все миграции Alembic (создаёт/обновляет схему БД)."""
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")


def reset_database() -> None:
    """Полностью очищает БД (удаляет все таблицы, включая служебную alembic_version)."""
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")


def round_to_step(qty: int, step: int, minimum: int) -> int:
    """Округляет количество до кратности заказа, не меньше минимальной партии."""
    qty = max(qty, minimum)
    return max(step, round(qty / step) * step)


def local_to_utc(day: date, hh: int, mm: int) -> datetime:
    """Время по Бишкеку → UTC (для полей created_at)."""
    return datetime.combine(day, time(hh, mm), tzinfo=settings.tz).astimezone(timezone.utc)


def seed(db: Session) -> None:
    rnd = random.Random(2026)  # фиксированное зерно — данные одинаковы при каждом запуске
    today = now_local().date()
    now_utc = datetime.now(timezone.utc)

    # --- Настройки ---
    for key, value in {"order_deadline": settings.order_deadline, "default_safety_percent": "5",
                       "currency": settings.currency_label, "timezone": settings.timezone}.items():
        db.add(AppSetting(key=key, value=value))

    # --- Администратор ---
    admin = User(login=ADMIN_LOGIN, password_hash=hash_password(ADMIN_PASSWORD),
                 role=UserRole.ADMIN, full_name="Тимур Асанов")
    db.add(admin)

    # --- Кофейни и их сотрудники ---
    partners: dict[str, Partner] = {}
    partner_users: dict[str, User] = {}
    for login, pwd, name, legal, addr, notes, contact, phone, email, route in PARTNERS:
        p = Partner(name=name, legal_name=legal, address=addr, delivery_notes=notes,
                    contact_person=contact, phone=phone, email=email, route_order=route)
        u = User(login=login, password_hash=hash_password(pwd), role=UserRole.PARTNER,
                 full_name=contact, partner=p)
        db.add_all([p, u])
        partners[login], partner_users[login] = p, u

    # --- Категории ---
    cats = {slug: Category(slug=slug, name=name, accent_color=color, sort_order=i)
            for i, (slug, name, color) in enumerate(CATEGORIES)}
    db.add_all(cats.values())

    # --- Сырьё ---
    ingredients = {name: Ingredient(name=name, unit=unit, price_per_unit=D(price), stock_qty=D(stock))
                   for name, unit, price, stock in INGREDIENTS}
    db.add_all(ingredients.values())

    # --- Продукция и ТТК ---
    products: dict[str, Product] = {}
    for i, (cat, name, descr, weight, step, min_qty, price, (output, waste, recipe)) in enumerate(PRODUCTS):
        prod = Product(category=cats[cat], name=name, description=descr, weight_g=weight,
                       order_step=step, min_qty=min_qty, wholesale_price=D(price), sort_order=i)
        card = TechCard(product=prod, output_qty=output, waste_percent=D(waste),
                        process_notes="Замес → расстойка → формовка → выпечка 180 °C.")
        card.items = [TechCardItem(ingredient=ingredients[ing], quantity=D(str(q))) for ing, q in recipe]
        db.add(prod)
        products[name] = prod
    db.flush()

    costs = {name: unit_cost(p.tech_card) for name, p in products.items()}

    # --- Заказы: 7 прошлых дней + сегодня (доставлены) и завтра (приняты) ---
    seq_by_date: dict[date, int] = {}
    order_days = [today - timedelta(days=d) for d in range(7, -1, -1)] + [today + timedelta(days=1)]

    for day in order_days:
        is_future = day > today
        weekend_boost = 1.25 if day.weekday() in (4, 5) else 1.0  # пятница и суббота — больше гостей
        for login, profile in ORDER_PROFILES.items():
            # Иногда кофейня пропускает день (но на завтра все, кроме одной, уже заказали)
            if is_future and login == "samal":
                continue
            if not is_future and rnd.random() < 0.12:
                continue

            seq_by_date[day] = seq_by_date.get(day, 0) + 1
            order = Order(
                number=f"BULO-{day:%y%m%d}-{seq_by_date[day]:04d}",
                partner=partners[login],
                created_by=partner_users[login],
                delivery_date=day,
                comment=rnd.choice(COMMENTS),
            )
            # Время оформления — вечер накануне, до дедлайна 22:00
            created = local_to_utc(day - timedelta(days=1), rnd.randint(17, 21), rnd.randint(0, 59))
            if created > now_utc:  # заказ на завтра не может быть «оформлен в будущем»
                created = now_utc - timedelta(minutes=rnd.randint(20, 300))
            order.created_at = order.updated_at = created

            for pname, base in profile.items():
                prod = products[pname]
                qty = round_to_step(int(base * weekend_boost * rnd.uniform(0.75, 1.3)), prod.order_step, prod.min_qty)
                order.items.append(OrderItem(
                    product=prod, product_name=prod.name, unit_price=prod.wholesale_price,
                    unit_cost=costs[pname], quantity=qty, line_total=prod.wholesale_price * qty,
                ))
            order.recalc_totals()

            # Статусы и журнал аудита
            history = [(None, OrderStatus.ACCEPTED, created, partner_users[login])]
            if is_future:
                order.status = OrderStatus.ACCEPTED
            elif rnd.random() < 0.06:
                order.status = OrderStatus.CANCELLED
                order.cancel_reason = "Кофейня закрыта на санитарный день"
                history.append((OrderStatus.ACCEPTED, OrderStatus.CANCELLED, created + timedelta(minutes=40), partner_users[login]))
            else:
                # Цепочка «Принят → В цехе → Готов → Доставлен». Для сегодняшних заказов
                # применяем только те переходы, время которых уже наступило.
                order.status = OrderStatus.ACCEPTED
                chain = [(OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, 22, 15),
                         (OrderStatus.IN_PRODUCTION, OrderStatus.READY, 5, 40),
                         (OrderStatus.READY, OrderStatus.DELIVERED, 7, 10 + 8 * partners[login].route_order)]
                for src, dst, hh, mm in chain:
                    when_day = day - timedelta(days=1) if hh >= 12 else day
                    when = local_to_utc(when_day, hh, mm)
                    if when > now_utc:
                        break
                    history.append((src, dst, when, admin))
                    order.status = dst
            order.history = [OrderStatusHistory(from_status=s, to_status=t, changed_at=at, changed_by=by)
                             for s, t, at, by in history]
            db.add(order)

    # --- Производственные смены: закрыты те, что уже отработаны (после 07:50 дня доставки) ---
    for day in order_days:
        closed_at = local_to_utc(day, 7, 50)
        closed = closed_at <= now_utc
        db.add(ProductionShift(production_date=day, is_closed=closed,
                               closed_at=closed_at if closed else None,
                               closed_by=admin if closed else None))
    db.commit()


def main() -> None:
    reset = "--reset" in sys.argv
    if reset:
        print("• Очищаю базу данных…")
        reset_database()
    print("• Применяю миграции…")
    run_migrations()

    with SessionLocal() as db:
        if db.scalar(select(User).limit(1)) is not None:
            print("✓ База уже заполнена. Для пересоздания: python seed.py --reset")
            return
        print("• Заполняю демо-данными (Бишкек)…")
        seed(db)
        orders = db.query(Order).count()
        tomorrow = now_local().date() + timedelta(days=1)

    print(f"✓ Готово: 4 кофейни, 12 видов сырья, 8 изделий с ТТК, заказов в истории: {orders}.")
    print(f"  Заказы на завтра ({tomorrow:%d.%m.%Y}) принимаются до {deadline_for(tomorrow):%d.%m %H:%M} по Бишкеку.")
    print("  Демо-доступы — в README.md, раздел «Демо-доступы».")


if __name__ == "__main__":
    # Консоль Windows: принудительно UTF-8, чтобы кириллица и символы ✓ печатались корректно
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
