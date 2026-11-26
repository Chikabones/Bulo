"""
HTML-страницы обеих ролей.

Страницы отдают «каркас» и первичные данные; интерактив (корзина,
фильтры, смена статусов) работает через JSON API без перезагрузки.
Разделы, которые появятся на следующих этапах, пока показывают заглушку.
"""
from datetime import timedelta

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import deadline_for, nearest_open_date, now_local, seconds_left
from app.core.deps import get_optional_user, require_admin, require_partner
from app.database import get_db
from app.models import Order, OrderItem, OrderStatus, OrderStatusHistory, Product, User
from app.routers.auth import home_url_for
from app.services import order_service, partner_service
from app.services.errors import ServiceError
from app.services.analytics_service import dashboard
from app.services.export.invoice_pdf import build_invoice_pdf, invoice_filename
from app.templating import templates

router = APIRouter(include_in_schema=False)

# Пункты бокового меню администратора: (url, название, иконка, этап готовности)
ADMIN_NAV = [
    ("/admin", "Дашборд", "dashboard", 1),
    ("/admin/production", "Производство", "factory", 1),
    ("/admin/procurement", "Закупка сырья", "basket", 1),
    ("/admin/products", "Каталог", "croissant", 1),
    ("/admin/ingredients", "Сырьё и ТТК", "flask", 1),
    ("/admin/partners", "Партнёры", "store", 1),
    ("/admin/ui-kit", "Дизайн-система", "palette", 1),
]

# Нижняя панель вкладок партнёра
PARTNER_NAV = [
    ("/partner", "Главная", "home"),
    ("/partner/catalog", "Каталог", "croissant"),
    ("/partner/orders", "Заказы", "receipt"),
    ("/partner/profile", "Профиль", "user"),
]

# Заглушки разделов будущих этапов: url → (заголовок, этап, описание)
UPCOMING: dict[str, tuple[str, int, str]] = {}  # все разделы реализованы


def _admin_ctx(request: Request, user: User, active: str, **extra) -> dict:
    return {"user": user, "nav": ADMIN_NAV, "active": active, **extra}


def _partner_ctx(request: Request, user: User, active: str, **extra) -> dict:
    return {"user": user, "partner": user.partner, "nav": PARTNER_NAV, "active": active, **extra}


# ----------------------------- Общие -----------------------------

@router.get("/")
def root(user: User | None = Depends(get_optional_user)):
    """Корень сайта: отправляем пользователя в его кабинет или на вход."""
    target = home_url_for(user) if user else "/login"
    return RedirectResponse(target, status.HTTP_303_SEE_OTHER)


# ----------------------------- Администратор -----------------------------

@router.get("/admin", response_class=HTMLResponse)
def admin_dashboard(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Главный экран цеха: KPI на завтра, динамика заказов, топ-5 позиций, итоги недели."""
    today = now_local().date()
    tomorrow = today + timedelta(days=1)
    data = dashboard(db, today)
    recent = db.scalars(
        select(Order)
        .options(selectinload(Order.partner))
        .where(Order.delivery_date == tomorrow)
        .order_by(Order.created_at.desc())
    ).all()
    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        _admin_ctx(request, user, "/admin", kpi=data["kpi"], d=data, orders=recent,
                   deadline=deadline_for(tomorrow), now=now_local(),
                   chart_json={"series": data["series"], "top": data["top"]}),
    )


@router.get("/admin/ui-kit", response_class=HTMLResponse)
def admin_ui_kit(request: Request, user: User = Depends(require_admin)):
    """Витрина дизайн-системы BULO: цвета, типографика, кнопки, бейджи, уведомления."""
    return templates.TemplateResponse(
        request, "admin/ui_kit.html",
        _admin_ctx(request, user, "/admin/ui-kit", statuses=list(OrderStatus)),
    )


def _plan_date(request: Request):
    """Дата плана из ?date=YYYY-MM-DD, по умолчанию — завтра (ночная смена печёт на завтра)."""
    from datetime import date as _date
    raw = request.query_params.get("date", "")
    try:
        return _date.fromisoformat(raw)
    except ValueError:
        return now_local().date() + timedelta(days=1)


@router.get("/admin/production", response_class=HTMLResponse)
def admin_production(request: Request, user: User = Depends(require_admin)):
    """Производственный план: сводка, матрица по кофейням, статусы заказов."""
    return templates.TemplateResponse(request, "admin/production.html",
                                      _admin_ctx(request, user, "/admin/production",
                                                 plan_date=_plan_date(request), today=now_local().date()))


@router.get("/admin/procurement", response_class=HTMLResponse)
def admin_procurement(request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Калькулятор закупки сырья по ТТК."""
    from app.services.procurement_service import default_safety_percent
    return templates.TemplateResponse(request, "admin/procurement.html",
                                      _admin_ctx(request, user, "/admin/procurement",
                                                 plan_date=_plan_date(request), today=now_local().date(),
                                                 default_safety=default_safety_percent(db)))


@router.get("/admin/products", response_class=HTMLResponse)
def admin_products(request: Request, user: User = Depends(require_admin)):
    """Каталог продукции и стоп-лист (данные — через /api/admin/products)."""
    return templates.TemplateResponse(request, "admin/products.html", _admin_ctx(request, user, "/admin/products"))


@router.get("/admin/ingredients", response_class=HTMLResponse)
def admin_ingredients(request: Request, user: User = Depends(require_admin)):
    """Справочник сырья и список ТТК с себестоимостью."""
    return templates.TemplateResponse(request, "admin/ingredients.html",
                                      _admin_ctx(request, user, "/admin/ingredients"))


@router.get("/admin/techcards/{product_id}", response_class=HTMLResponse)
def admin_techcard(product_id: int, request: Request, user: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    """Конструктор ТТК: рецепт изделия с расчётом себестоимости и маржи на лету."""
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Позиция не найдена")
    return templates.TemplateResponse(request, "admin/techcard.html",
                                      _admin_ctx(request, user, "/admin/ingredients", product=product))


@router.get("/admin/partners", response_class=HTMLResponse)
def admin_partners(request: Request, user: User = Depends(require_admin)):
    return templates.TemplateResponse(request, "admin/partners.html", _admin_ctx(request, user, "/admin/partners"))


@router.get("/admin/partners/{partner_id}", response_class=HTMLResponse)
def admin_partner_detail(partner_id: int, request: Request, user: User = Depends(require_admin),
                         db: Session = Depends(get_db)):
    """Карточка кофейни: статистика заказов, топ позиций, последние заказы, управление доступом."""
    try:
        stats = partner_service.partner_stats(db, partner_id)
    except ServiceError as e:
        raise HTTPException(e.status_code, e.message)
    return templates.TemplateResponse(
        request, "admin/partner_detail.html",
        _admin_ctx(request, user, "/admin/partners", s=stats, p=stats["partner"],
                   p_json=partner_service.partner_to_dict(stats["partner"])),
    )


# ----------------------------- Партнёр -----------------------------

@router.get("/partner", response_class=HTMLResponse)
def partner_home(request: Request, user: User = Depends(require_partner), db: Session = Depends(get_db)):
    target_date = nearest_open_date()
    tomorrow = now_local().date() + timedelta(days=1)
    last_order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.partner_id == user.partner_id, Order.status != OrderStatus.CANCELLED)
        .order_by(Order.delivery_date.desc(), Order.id.desc())
        .limit(1)
    )
    upcoming = db.scalars(
        select(Order)
        .where(Order.partner_id == user.partner_id, Order.delivery_date >= tomorrow,
               Order.status != OrderStatus.CANCELLED)
        .order_by(Order.delivery_date)
    ).all()
    # Заказ на ближайшую открытую дату (если есть — кнопка «Изменить заказ» вместо «Оформить»)
    target_order = next((o for o in upcoming if o.delivery_date == target_date), None)
    return templates.TemplateResponse(
        request,
        "partner/home.html",
        _partner_ctx(
            request, user, "/partner",
            target_date=target_date,
            tomorrow=tomorrow,
            tomorrow_open=target_date == tomorrow,
            deadline_iso=deadline_for(target_date).isoformat(),
            seconds_left=seconds_left(target_date),
            last_order=last_order,
            upcoming=upcoming,
            target_order=target_order,
        ),
    )


@router.get("/partner/catalog", response_class=HTMLResponse)
def partner_catalog(request: Request, user: User = Depends(require_partner)):
    """
    Каталог + корзина + оформление ночного заказа.
    Параметры: ?date=YYYY-MM-DD — выбрать дату; ?repeat=1 — заполнить корзину прошлым заказом;
               ?from=<id> — заполнить корзину составом конкретного заказа из истории.
    Данные страница подгружает сама через /api/partner/* (без перезагрузки).
    """
    return templates.TemplateResponse(
        request, "partner/catalog.html",
        _partner_ctx(request, user, "/partner/catalog",
                     initial_date=request.query_params.get("date", ""),
                     repeat=request.query_params.get("repeat") == "1",
                     from_order=int(request.query_params["from"]) if request.query_params.get("from", "").isdigit() else 0),
    )


@router.get("/partner/orders", response_class=HTMLResponse)
def partner_orders(request: Request, user: User = Depends(require_partner)):
    """История заказов: фильтры и список подгружаются через /api/partner/orders."""
    return templates.TemplateResponse(
        request, "partner/orders.html",
        _partner_ctx(request, user, "/partner/orders", statuses=list(OrderStatus)),
    )


@router.get("/partner/orders/{order_id}", response_class=HTMLResponse)
def partner_order_detail(order_id: int, request: Request, user: User = Depends(require_partner),
                         db: Session = Depends(get_db)):
    """Карточка заказа: состав, хронология статусов, накладная, действия."""
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.product),
                 selectinload(Order.history).selectinload(OrderStatusHistory.changed_by))
        .where(Order.id == order_id, Order.partner_id == user.partner_id)
    )
    if order is None:  # чужой или несуществующий заказ
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Заказ не найден")
    return templates.TemplateResponse(
        request, "partner/order_detail.html",
        _partner_ctx(request, user, "/partner/orders", order=order,
                     editable=order_service.is_editable(order),
                     deadline=deadline_for(order.delivery_date),
                     steps=[OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, OrderStatus.READY, OrderStatus.DELIVERED]),
    )


@router.get("/partner/orders/{order_id}/invoice.pdf")
def partner_invoice(order_id: int, user: User = Depends(require_partner), db: Session = Depends(get_db)):
    """Скачивание PDF-накладной по заказу своей кофейни."""
    order = db.scalar(
        select(Order).options(selectinload(Order.items).selectinload(OrderItem.product), selectinload(Order.partner))
        .where(Order.id == order_id, Order.partner_id == user.partner_id)
    )
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Заказ не найден")
    return pdf_response(build_invoice_pdf(order), invoice_filename(order))


@router.get("/partner/profile", response_class=HTMLResponse)
def partner_profile(request: Request, user: User = Depends(require_partner), db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request, "partner/profile.html",
        _partner_ctx(request, user, "/partner/profile", stats=order_service.partner_stats(db, user.partner_id)),
    )


def pdf_response(content: bytes, filename: str) -> Response:
    """Ответ с PDF-файлом. Имя файла — латиницей (+ RFC 5987 для любых браузеров)."""
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}"},
    )


# ----------------------------- Заглушки будущих этапов -----------------------------

def _make_upcoming_view(path: str):
    title, stage, description = UPCOMING[path]
    is_admin_page = path.startswith("/admin")
    dep = require_admin if is_admin_page else require_partner

    def view(request: Request, user: User = Depends(dep)):
        ctx_fn = _admin_ctx if is_admin_page else _partner_ctx
        tpl = "admin/upcoming.html" if is_admin_page else "partner/upcoming.html"
        return templates.TemplateResponse(
            request, tpl,
            ctx_fn(request, user, path, title=title, stage=stage, description=description),
        )

    return view


for _path in UPCOMING:
    router.add_api_route(_path, _make_upcoming_view(_path), methods=["GET"], response_class=HTMLResponse)
