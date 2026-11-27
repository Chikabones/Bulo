"""
HTML-страницы. Все требуют входа; набор разделов зависит от роли.

  /app/...    — кабинет кофейни (branch_staff, network_manager): Заказ, Списания, Мои заявки,
                Филиалы (только управляющий), Профиль. Статистика кофейням не показывается.
  /admin/...  — цех и руководство: план, статусы точек, закупка, списания; руководству
                дополнительно — дашборд, сети и филиалы, пользователи, каталог, сырьё и ТТК.

Страницы отдают «каркас» и первичные данные; интерактив работает через JSON API без перезагрузки.
"""
from datetime import date as date_type
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.deadline import deadline_for, now_local
from app.core.deps import (
    get_optional_user, home_url_for, require_client, require_management, require_manager, require_staff,
)
from app.database import get_db
from app.models import (
    MANAGEMENT_ROLES, ROLE_LABELS, Branch, Order, OrderItem, OrderStatus, OrderStatusHistory, Product, User,
)
from app.services import org_service, scope
from app.services import order_service
from app.services.analytics_service import dashboard
from app.services.export.invoice_pdf import build_invoice_pdf, invoice_filename
from app.templating import templates

router = APIRouter(include_in_schema=False)

# Боковое меню цеха/руководства: (url, название, иконка, кто видит)
STAFF, MGMT = "staff", "mgmt"
ADMIN_NAV = [
    ("/admin", "Дашборд", "dashboard", MGMT),
    ("/admin/tomorrow", "Заказы на завтра", "calendar", STAFF),
    ("/admin/production", "Производство", "factory", STAFF),
    ("/admin/procurement", "Закупка сырья", "basket", STAFF),
    ("/admin/write-offs", "Списания", "box", STAFF),
    ("/admin/networks", "Сети и филиалы", "store", MGMT),
    ("/admin/users", "Пользователи", "user", MGMT),
    ("/admin/products", "Каталог", "croissant", MGMT),
    ("/admin/ingredients", "Сырьё и ТТК", "flask", MGMT),
    ("/admin/ui-kit", "Дизайн-система", "palette", MGMT),
]


def _admin_nav(user: User) -> list[tuple]:
    return [(url, label, ico, 1) for url, label, ico, who in ADMIN_NAV
            if who == STAFF or user.role in MANAGEMENT_ROLES]


def _client_nav(user: User) -> list[tuple]:
    nav = [("/app/order", "Заказ", "plus"), ("/app/write-offs", "Списания", "box"),
           ("/app/orders", "Заявки", "receipt")]
    if user.is_manager:
        nav.append(("/app/branches", "Филиалы", "store"))
    nav.append(("/app/profile", "Профиль", "user"))
    return nav


def _admin_ctx(request: Request, user: User, active: str, **extra) -> dict:
    return {"user": user, "nav": _admin_nav(user), "active": active, "is_mgmt": user.role in MANAGEMENT_ROLES, **extra}


def _client_ctx(db: Session, user: User, active: str, **extra) -> dict:
    branches = scope.visible_branches(db, user)
    return {
        "user": user, "network": user.network, "nav": _client_nav(user), "active": active,
        "branches": branches,
        "branches_json": [{"id": b.id, "name": b.name, "display_name": b.display_name, "is_active": b.is_active}
                          for b in branches],
        "home_branch_id": user.branch_id or next((b.id for b in branches if b.is_active), None),
        **extra,
    }


def _plan_date(request: Request) -> date_type:
    """Дата из ?date=YYYY-MM-DD, по умолчанию — завтра (ночная смена печёт на завтра)."""
    try:
        return date_type.fromisoformat(request.query_params.get("date", ""))
    except ValueError:
        return now_local().date() + timedelta(days=1)


def pdf_response(content: bytes, filename: str) -> Response:
    """Ответ с PDF-файлом. Имя файла — латиницей (+ RFC 5987 для любых браузеров)."""
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}"})


# ============================= Общие =============================

@router.get("/")
def root(user: User | None = Depends(get_optional_user)):
    """Корень сайта: в свой кабинет или на вход."""
    return RedirectResponse(home_url_for(user) if user else "/login", status.HTTP_303_SEE_OTHER)


# ============================= Руководство =============================

@router.get("/admin", response_class=HTMLResponse)
def admin_dashboard(request: Request, user: User = Depends(require_management), db: Session = Depends(get_db)):
    """Главный экран руководства: KPI на завтра, кто отправил заказ, динамика, топ-5, итоги недели."""
    today = now_local().date()
    tomorrow = today + timedelta(days=1)
    data = dashboard(db, today)
    recent = db.scalars(
        select(Order).options(selectinload(Order.branch).selectinload(Branch.network))
        .where(Order.delivery_date == tomorrow).order_by(Order.created_at.desc())
    ).all()
    return templates.TemplateResponse(request, "admin/dashboard.html", _admin_ctx(
        request, user, "/admin", kpi=data["kpi"], d=data, orders=recent, deadline=deadline_for(tomorrow),
        now=now_local(), chart_json={"series": data["series"], "top": data["top"]}))


@router.get("/admin/ui-kit", response_class=HTMLResponse)
def admin_ui_kit(request: Request, user: User = Depends(require_management)):
    return templates.TemplateResponse(request, "admin/ui_kit.html",
                                      _admin_ctx(request, user, "/admin/ui-kit", statuses=list(OrderStatus)))


@router.get("/admin/networks", response_class=HTMLResponse)
def admin_networks(request: Request, user: User = Depends(require_management)):
    """Сети и их филиалы: создание, правка, блокировка, бариста точек."""
    return templates.TemplateResponse(request, "admin/networks.html", _admin_ctx(request, user, "/admin/networks"))


@router.get("/admin/users", response_class=HTMLResponse)
def admin_users(request: Request, user: User = Depends(require_management)):
    """Все аккаунты: роли, привязка к сети/филиалу, выдача доступа, блокировка."""
    return templates.TemplateResponse(request, "admin/users.html", _admin_ctx(
        request, user, "/admin/users", role_labels=ROLE_LABELS, roles=org_service.roles_for(user)))


@router.get("/admin/products", response_class=HTMLResponse)
def admin_products(request: Request, user: User = Depends(require_management)):
    return templates.TemplateResponse(request, "admin/products.html", _admin_ctx(request, user, "/admin/products"))


@router.get("/admin/ingredients", response_class=HTMLResponse)
def admin_ingredients(request: Request, user: User = Depends(require_management)):
    return templates.TemplateResponse(request, "admin/ingredients.html",
                                      _admin_ctx(request, user, "/admin/ingredients"))


@router.get("/admin/techcards/{product_id}", response_class=HTMLResponse)
def admin_techcard(product_id: int, request: Request, user: User = Depends(require_management),
                   db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Позиция не найдена")
    return templates.TemplateResponse(request, "admin/techcard.html",
                                      _admin_ctx(request, user, "/admin/ingredients", product=product))


# ============================= Цех + руководство =============================

@router.get("/admin/tomorrow", response_class=HTMLResponse)
def admin_tomorrow(request: Request, user: User = Depends(require_staff)):
    """Заказ на завтра: все точки по сетям, статусы, сводка по позициям, лента событий."""
    return templates.TemplateResponse(request, "admin/tomorrow.html", _admin_ctx(
        request, user, "/admin/tomorrow", plan_date=_plan_date(request), today=now_local().date()))


@router.get("/admin/production", response_class=HTMLResponse)
def admin_production(request: Request, user: User = Depends(require_staff)):
    """План на дату: сводка, по сетям, матрица фасовки, статус точек, заказы и статусы."""
    return templates.TemplateResponse(request, "admin/production.html", _admin_ctx(
        request, user, "/admin/production", plan_date=_plan_date(request), today=now_local().date()))


@router.get("/admin/procurement", response_class=HTMLResponse)
def admin_procurement(request: Request, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    from app.services.procurement_service import default_safety_percent
    return templates.TemplateResponse(request, "admin/procurement.html", _admin_ctx(
        request, user, "/admin/procurement", plan_date=_plan_date(request), today=now_local().date(),
        default_safety=default_safety_percent(db)))


@router.get("/admin/write-offs", response_class=HTMLResponse)
def admin_write_offs(request: Request, user: User = Depends(require_staff)):
    """Списания по точкам: фильтры по дате, сети и филиалу, итоги, выгрузка."""
    return templates.TemplateResponse(request, "admin/write_offs.html", _admin_ctx(
        request, user, "/admin/write-offs", today=now_local().date()))


# ============================= Кабинет кофейни =============================

@router.get("/app")
def client_home(user: User = Depends(require_client)):
    return RedirectResponse("/app/order", status.HTTP_303_SEE_OTHER)


@router.get("/app/order", response_class=HTMLResponse)
def client_order(request: Request, user: User = Depends(require_client), db: Session = Depends(get_db)):
    """
    Вкладка «Заказ»: по умолчанию — завтра, любая дата вперёд через календарь.
    Параметры: ?date=YYYY-MM-DD, ?branch=<id>, ?repeat=1, ?from=<id заказа>.
    """
    q = request.query_params
    return templates.TemplateResponse(request, "client/order.html", _client_ctx(
        db, user, "/app/order",
        initial_date=q.get("date", ""), repeat=q.get("repeat") == "1",
        from_order=int(q["from"]) if q.get("from", "").isdigit() else 0,
        initial_branch=int(q["branch"]) if q.get("branch", "").isdigit() else 0))


@router.get("/app/write-offs", response_class=HTMLResponse)
def client_write_offs(request: Request, user: User = Depends(require_client), db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "client/write_offs.html", _client_ctx(
        db, user, "/app/write-offs", today=now_local().date()))


@router.get("/app/orders", response_class=HTMLResponse)
def client_orders(request: Request, user: User = Depends(require_client), db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "client/orders.html", _client_ctx(
        db, user, "/app/orders", statuses=list(OrderStatus)))


@router.get("/app/orders/{order_id}", response_class=HTMLResponse)
def client_order_detail(order_id: int, request: Request, user: User = Depends(require_client),
                        db: Session = Depends(get_db)):
    order = scope.get_visible_order(
        db, user, order_id,
        selectinload(Order.items).selectinload(OrderItem.product),
        selectinload(Order.history).selectinload(OrderStatusHistory.changed_by))
    return templates.TemplateResponse(request, "client/order_detail.html", _client_ctx(
        db, user, "/app/orders", order=order, editable=order_service.is_editable(order),
        deadline=deadline_for(order.delivery_date),
        steps=[OrderStatus.ACCEPTED, OrderStatus.IN_PRODUCTION, OrderStatus.READY, OrderStatus.DELIVERED]))


@router.get("/app/orders/{order_id}/invoice.pdf")
def client_invoice(order_id: int, user: User = Depends(require_client), db: Session = Depends(get_db)):
    order = scope.get_visible_order(db, user, order_id, selectinload(Order.items).selectinload(OrderItem.product))
    return pdf_response(build_invoice_pdf(order), invoice_filename(order))


@router.get("/app/branches", response_class=HTMLResponse)
def client_branches(request: Request, user: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Вкладка «Филиалы» управляющего сети: свои точки, «+ Добавить филиал», бариста."""
    return templates.TemplateResponse(request, "client/branches.html", _client_ctx(db, user, "/app/branches"))


@router.get("/app/profile", response_class=HTMLResponse)
def client_profile(request: Request, user: User = Depends(require_client), db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "client/profile.html", _client_ctx(db, user, "/app/profile"))
