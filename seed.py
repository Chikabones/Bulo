"""
Наполнение базы тестовыми данными BULO (Бишкек).

    python seed.py          — применить миграции и заполнить БД демо-данными, если она пустая
    python seed.py --reset  — удалить все данные и заполнить заново
    python seed.py --init --login boss --name "Имя Фамилия"
                            — БОЕВОЙ запуск: только миграции, справочники (категории, настройки)
                              и аккаунт гендиректора со случайным паролем (показывается один раз)

Демо-данные и --reset работают только при DEBUG=true: на сервере (DEBUG=false) они запрещены,
чтобы в боевую базу не попали тестовые аккаунты с известными паролями.

Создаётся:
  • руководство и цех: гендиректор, заместитель, сотрудник цеха;
  • сети Zebra Coffee (4 филиала), Неро (3), Зерно (2) с управляющими и бариста;
  • группа «Одиночные кофейни» (2 точки) — у каждой свой аккаунт бариста;
  • 5 категорий, 12 видов сырья, 8 позиций выпечки с заполненными ТТК;
  • история заказов за 7 дней (+ сегодня), заказы на завтра (часть точек ещё не отправила),
    списания за неделю.

ВАЖНО: это тестовые данные для демонстрации. Названия сетей используются как пример
клиентов; адреса, люди, телефоны, юрлица и все заказы вымышлены.
Даты считаются относительно текущего дня по Бишкеку, поэтому демо всегда «живое».
"""
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from alembic import command
from alembic.config import Config
from sqlalchemy import MetaData, select
from sqlalchemy.orm import Session

from app.config import BASE_DIR, settings
from app.core.deadline import deadline_for, now_local
from app.core.security import generate_password, hash_password
from app.database import SessionLocal, engine
from app.models import (
    AppSetting,
    Branch,
    Category,
    Ingredient,
    Network,
    NetworkKind,
    Order,
    OrderItem,
    OrderStatus,
    OrderStatusHistory,
    Product,
    ProductionShift,
    TechCard,
    TechCardItem,
    User,
    UserRole,
    WriteOff,
    WriteOffReason,
)
from app.services.costing_service import unit_cost

D = Decimal

# ---------------------------------------------------------------------------
# Тестовые аккаунты. В реальной работе пароли выдаёт генератор (показываются один раз).
# ---------------------------------------------------------------------------
STAFF_USERS = [
    # логин, пароль, роль, ФИО, телефон
    ("director", "director2026", UserRole.DIRECTOR, "Тимур Асанов", "+996555100200"),
    ("deputy", "deputy2026", UserRole.DEPUTY, "Айжан Мамытова", "+996555100201"),
    ("workshop", "workshop2026", UserRole.WORKSHOP, "Руслан Бекташев", "+996555100202"),
]

# Сети: название, тип, контакт, телефон, (логин управляющего, пароль, ФИО) или None, филиалы
# Филиал: (короткое имя, логин бариста, адрес, примечание курьеру, телефон, порядок маршрута, юрлицо)
NETWORKS = [
    ("Zebra Coffee", NetworkKind.CHAIN, "Азамат Жээнбеков", "+996700300100",
     ("zebra", "zebra2026", "Азамат Жээнбеков"), [
         ("Чуй", "zebra_chui", "г. Бишкек, пр. Чуй, 147", "Вход со двора, звонить на ресепшн",
          "+996700300101", 1, "ОсОО «Зебра Кофе» (тест)"),
         ("ЦУМ", "zebra_tsum", "г. Бишкек, пр. Чуй, 155, 1 этаж", "Служебный вход с ул. Шопокова",
          "+996700300102", 2, "ОсОО «Зебра Кофе» (тест)"),
         ("Ахунбаева", "zebra_ahunbaeva", "г. Бишкек, ул. Ахунбаева, 119", None,
          "+996700300103", 6, "ОсОО «Зебра Кофе» (тест)"),
         ("Асанбай", "zebra_asanbay", "г. Бишкек, мкр. Асанбай, 12/1", "Парковка у шлагбаума",
          "+996700300104", 9, "ОсОО «Зебра Кофе» (тест)"),
     ]),
    ("Неро", NetworkKind.CHAIN, "Элина Касымова", "+996772400100",
     ("nero", "nero2026", "Элина Касымова"), [
         ("Киевская", "nero_kievskaya", "г. Бишкек, ул. Киевская, 95", "Привозить до 07:30",
          "+996772400101", 3, "ОсОО «Неро Бишкек» (тест)"),
         ("Эркиндик", "nero_erkindik", "г. Бишкек, бул. Эркиндик, 35", "Вход с бульвара",
          "+996772400102", 4, "ОсОО «Неро Бишкек» (тест)"),
         ("Мира", "nero_mira", "г. Бишкек, пр. Мира, 26", None,
          "+996772400103", 8, "ОсОО «Неро Бишкек» (тест)"),
     ]),
    ("Зерно", NetworkKind.CHAIN, "Данияр Токтосунов", "+996557500100",
     ("zerno", "zerno2026", "Данияр Токтосунов"), [
         ("Токтогула", "zerno_toktogula", "г. Бишкек, ул. Токтогула, 125", "Звонок за 10 минут",
          "+996557500101", 5, "ИП Токтосунов Д. (тест)"),
         ("Джал", "zerno_djal", "г. Бишкек, мкр. Джал, 23", None,
          "+996557500102", 10, "ИП Токтосунов Д. (тест)"),
     ]),
    ("Одиночные кофейни", NetworkKind.INDEPENDENT, None, None, None, [
        ("Кофейня «Тоо»", "too", "г. Бишкек, ул. Исанова, 42", "Служебный вход",
         "+996700234561", 7, "ИП Абдыкадыров Н. (тест)"),
        ("Кофейня «Самал»", "samal", "г. Бишкек, ул. Боконбаева, 108", "Оставить у бариста",
         "+996557456783", 11, "ИП Осмонов Б. (тест)"),
    ]),
]

# Филиалы, которые ещё НЕ отправили заказ на завтра (для демонстрации статусов точек)
NO_ORDER_TOMORROW = {"zebra_asanbay", "nero_mira", "samal"}

BARISTA_NAMES = ["Айгерим", "Нурлан", "Елена", "Бакыт", "Асель", "Тилек", "Мээрим", "Эрлан",
                 "Динара", "Санжар", "Камила"]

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

COMMENTS = [None, None, None, "Привезти до 07:30, вход со двора", "Пожалуйста, упаковать синнабоны отдельно",
            "Курьеру позвонить за 10 минут", None, "Сегодня у нас мероприятие — нужно к 07:00"]
WRITE_OFF_REASONS = [WriteOffReason.UNSOLD] * 5 + [WriteOffReason.EXPIRED] * 2 + [
    WriteOffReason.DAMAGED, WriteOffReason.DEFECT]


# ----------------------------------------------------------------------------

def run_migrations() -> None:
    """Применяет все миграции Alembic (создаёт/обновляет схему БД)."""
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")


def reset_database() -> None:
    """
    Полностью очищает БД: удаляет ВСЕ таблицы, которые в ней есть (в том числе таблицы
    старых версий схемы и служебную alembic_version), — поэтому работает с любой версией БД.
    """
    meta = MetaData()
    meta.reflect(bind=engine)
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        meta.drop_all(bind=conn)
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")


def round_to_step(qty: int, step: int, minimum: int) -> int:
    """Округляет количество до кратности заказа, не меньше минимальной партии."""
    qty = max(qty, minimum)
    return max(step, round(qty / step) * step)


def local_to_utc(day: date, hh: int, mm: int) -> datetime:
    """Время по Бишкеку → UTC (для полей created_at)."""
    return datetime.combine(day, time(hh, mm), tzinfo=settings.tz).astimezone(timezone.utc)


def staff_password(login: str) -> str:
    """Тестовый пароль бариста: логин + 2026 (см. README)."""
    return f"{login}2026"


def seed(db: Session) -> None:
    rnd = random.Random(2026)  # фиксированное зерно — данные одинаковы при каждом запуске
    today = now_local().date()
    now_utc = datetime.now(timezone.utc)

    # --- Настройки ---
    for key, value in {"order_deadline": settings.order_deadline, "default_safety_percent": "5",
                       "currency": settings.currency_label, "timezone": settings.timezone}.items():
        db.add(AppSetting(key=key, value=value))

    # --- Руководство и цех ---
    staff = {}
    for login, pwd, role, name, phone in STAFF_USERS:
        staff[login] = User(login=login, password_hash=hash_password(pwd), role=role, full_name=name, phone=phone)
        db.add(staff[login])
    director, workshop = staff["director"], staff["workshop"]
    db.flush()

    # --- Сети, филиалы, управляющие и бариста ---
    branches: dict[str, Branch] = {}
    baristas: dict[str, User] = {}
    names = iter(BARISTA_NAMES)
    for net_name, kind, contact, net_phone, manager, branch_rows in NETWORKS:
        net = Network(name=net_name, kind=kind, contact_person=contact, phone=net_phone)
        db.add(net)
        db.flush()
        if manager:
            m_login, m_pwd, m_name = manager
            db.add(User(login=m_login, password_hash=hash_password(m_pwd), role=UserRole.NETWORK_MANAGER,
                        full_name=m_name, phone=net_phone, network_id=net.id, created_by_id=director.id))
        for short, login, addr, notes, phone, route, legal in branch_rows:
            b = Branch(network_id=net.id, name=short, address=addr, delivery_notes=notes, phone=phone,
                       route_order=route, legal_name=legal, contact_person=None)
            db.add(b)
            db.flush()
            barista = User(login=login, password_hash=hash_password(staff_password(login)),
                           role=UserRole.BRANCH_STAFF, full_name=f"{next(names)} (бариста)",
                           network_id=net.id, branch_id=b.id, created_by_id=director.id)
            b.contact_person = barista.full_name.split(" (")[0]
            db.add(barista)
            branches[login], baristas[login] = b, barista
    db.flush()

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

    # --- «Профиль» заказа каждого филиала: 4–6 позиций с базовым количеством ---
    names_list = list(products)
    profiles = {}
    for login in branches:
        chosen = rnd.sample(names_list, rnd.randint(4, 6))
        profiles[login] = {n: rnd.choice([6, 8, 10, 12, 15, 20]) for n in chosen}

    # --- Заказы: 7 прошлых дней + сегодня и завтра ---
    seq_by_date: dict[date, int] = {}
    order_days = [today - timedelta(days=d) for d in range(7, -1, -1)] + [today + timedelta(days=1)]
    for day in order_days:
        is_future = day > today
        weekend_boost = 1.25 if day.weekday() in (4, 5) else 1.0  # пятница и суббота — больше гостей
        for login, profile in profiles.items():
            if is_future and login in NO_ORDER_TOMORROW:
                continue
            if not is_future and rnd.random() < 0.1:
                continue
            seq_by_date[day] = seq_by_date.get(day, 0) + 1
            author = baristas[login]
            order = Order(number=f"BULO-{day:%y%m%d}-{seq_by_date[day]:04d}", branch_id=branches[login].id,
                          created_by=author, delivery_date=day, comment=rnd.choice(COMMENTS))
            created = local_to_utc(day - timedelta(days=1), rnd.randint(17, 21), rnd.randint(0, 59))
            if created > now_utc:  # заказ на завтра не может быть «оформлен в будущем»
                created = now_utc - timedelta(minutes=rnd.randint(20, 300))
            order.created_at = order.updated_at = created
            for pname, base in profile.items():
                prod = products[pname]
                qty = round_to_step(int(base * weekend_boost * rnd.uniform(0.75, 1.3)), prod.order_step, prod.min_qty)
                order.items.append(OrderItem(product=prod, product_name=prod.name, unit_price=prod.wholesale_price,
                                             unit_cost=costs[pname], quantity=qty,
                                             line_total=prod.wholesale_price * qty))
            order.recalc_totals()

            history = [(None, OrderStatus.ACCEPTED, created, author)]
            if is_future:
                order.status = OrderStatus.ACCEPTED
            elif rnd.random() < 0.05:
                order.status = OrderStatus.CANCELLED
                order.cancel_reason = "Кофейня закрыта на санитарный день"
                history.append((OrderStatus.ACCEPTED, OrderStatus.CANCELLED, created + timedelta(minutes=40), author))
            else:
                # «Принят → Готовится → Готов» отмечает цех, «Доставлен» — руководство.
                # Для сегодняшних заказов применяем только наступившие по времени переходы.
                order.status = OrderStatus.ACCEPTED
                chain = [(OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, 22, 15, workshop),
                         (OrderStatus.IN_PRODUCTION, OrderStatus.READY, 5, 40, workshop),
                         (OrderStatus.READY, OrderStatus.DELIVERED, 7, 10 + 4 * branches[login].route_order, director)]
                for src, dst, hh, mm, who in chain:
                    when_day = day - timedelta(days=1) if hh >= 12 else day
                    when = local_to_utc(when_day, hh, min(mm, 59))
                    if when > now_utc:
                        break
                    history.append((src, dst, when, who))
                    order.status = dst
            order.history = [OrderStatusHistory(from_status=s, to_status=t, changed_at=at, changed_by=by)
                             for s, t, at, by in history]
            db.add(order)

    # --- Списания за последние 7 дней (вечером после смены) ---
    for d in range(7, 0, -1):
        day = today - timedelta(days=d)
        for login, profile in profiles.items():
            for _ in range(rnd.choice([0, 0, 1, 1, 2, 3])):
                pname = rnd.choice(list(profile))
                prod = products[pname]
                qty = rnd.randint(1, 4)
                reason = rnd.choice(WRITE_OFF_REASONS)
                db.add(WriteOff(
                    branch_id=branches[login].id, write_off_date=day, product_id=prod.id, product_name=prod.name,
                    quantity=qty, reason=reason, unit_price=prod.wholesale_price, amount=prod.wholesale_price * qty,
                    comment="Помялись при доставке" if reason == WriteOffReason.DAMAGED else None,
                    created_by_id=baristas[login].id, created_at=local_to_utc(day, 21, rnd.randint(0, 50)),
                ))

    # --- Производственные смены: закрыты те, что уже отработаны (после 07:50 дня доставки) ---
    for day in order_days:
        closed_at = local_to_utc(day, 7, 50)
        closed = closed_at <= now_utc
        db.add(ProductionShift(production_date=day, is_closed=closed,
                               closed_at=closed_at if closed else None, closed_by=director if closed else None))
    db.commit()


def _ensure_reference_data(db: Session) -> None:
    """Справочники, без которых нельзя завести каталог: настройки и категории (идемпотентно)."""
    for key, value in {"order_deadline": settings.order_deadline, "default_safety_percent": "5",
                       "currency": settings.currency_label, "timezone": settings.timezone}.items():
        if db.get(AppSetting, key) is None:
            db.add(AppSetting(key=key, value=value))
    existing = set(db.scalars(select(Category.slug)))
    for i, (slug, name, color) in enumerate(CATEGORIES):
        if slug not in existing:
            db.add(Category(slug=slug, name=name, accent_color=color, sort_order=i))
    db.flush()


def bootstrap_production(db: Session, login: str, full_name: str) -> str:
    """
    Боевой старт: справочники + аккаунт гендиректора со случайным паролем.
    Возвращает пароль (показать один раз). Демо-сетей, заказов и тестовых аккаунтов не создаёт.
    """
    login = (login or "").strip().lower()
    if len(login) < 3 or not login.replace("_", "").replace(".", "").isalnum():
        raise ValueError("Логин: минимум 3 символа, латиница, цифры, «_» или «.»")
    if len((full_name or "").strip()) < 2:
        raise ValueError("Укажите имя гендиректора: --name \"Имя Фамилия\"")
    if db.scalar(select(User).where(User.login == login)) is not None:
        raise ValueError(f"Логин «{login}» уже занят")
    _ensure_reference_data(db)
    password = generate_password(14)
    db.add(User(login=login, password_hash=hash_password(password), role=UserRole.DIRECTOR,
                full_name=full_name.strip()))
    db.commit()
    return password


def _arg(name: str) -> str | None:
    if name in sys.argv:
        i = sys.argv.index(name)
        return sys.argv[i + 1] if i + 1 < len(sys.argv) else None
    return None


def main() -> None:
    if "--init" in sys.argv:
        print("• Применяю миграции…")
        run_migrations()
        with SessionLocal() as db:
            try:
                password = bootstrap_production(db, _arg("--login") or "director", _arg("--name") or "")
            except ValueError as e:
                raise SystemExit(f"✗ {e}")
        print("✓ Справочники созданы, аккаунт гендиректора готов. Пароль показывается ОДИН раз:")
        print(f"    логин:  {(_arg('--login') or 'director').strip().lower()}")
        print(f"    пароль: {password}")
        print("  Сети, филиалы, каталог и остальные аккаунты заведите в интерфейсе /admin.")
        return

    if not settings.debug:
        raise SystemExit("✗ DEBUG=false: демо-данные и --reset на сервере запрещены. "
                         "Для боевой базы: python seed.py --init --login <логин> --name \"Имя Фамилия\"")

    reset = "--reset" in sys.argv
    if reset:
        print("• Очищаю базу данных…")
        reset_database()
    print("• Применяю миграции…")
    run_migrations()

    with SessionLocal() as db:
        if db.scalar(select(User).limit(1)) is not None:
            print("✓ База уже заполнена (миграции применены). Для пересоздания тестовых данных: python seed.py --reset")
            return
        print("• Заполняю тестовыми данными (Бишкек)…")
        seed(db)
        orders = db.query(Order).count()
        branches = db.query(Branch).count()
        tomorrow = now_local().date() + timedelta(days=1)

    print(f"✓ Готово: 4 группы клиентов, {branches} филиалов, 8 изделий с ТТК, заказов: {orders}.")
    print(f"  Заказы на завтра ({tomorrow:%d.%m.%Y}) принимаются до {deadline_for(tomorrow):%d.%m %H:%M} по Бишкеку.")
    print("  Тестовые логины всех ролей — в README.md, раздел «Тестовые доступы».")


if __name__ == "__main__":
    # Консоль Windows: принудительно UTF-8, чтобы кириллица и символы ✓ печатались корректно
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
