"""
Тесты этапа 6: аналитика дашборда и экспорт документов в Excel / PDF.
"""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from app.core.deadline import now_local
from app.models import Order, OrderItem, OrderStatus
from app.services import analytics_service as an

TODAY = now_local().date()
TOMORROW = TODAY + timedelta(days=1)


# ----------------------------- Аналитика -----------------------------

def test_delta_percent():
    assert an.delta_percent(110, 100) == 10.0
    assert an.delta_percent(Decimal("90"), Decimal("120")) == -25.0
    assert an.delta_percent(5, 0) is None


def test_daily_series_covers_range_and_matches_db(db):
    start = TODAY - timedelta(days=13)
    series = an.daily_series(db, start, TOMORROW)
    assert len(series) == 15 and series[0]["date"] == start.isoformat() and series[-1]["date"] == TOMORROW.isoformat()
    expected = db.scalar(select(func.sum(Order.total_amount)).where(
        Order.delivery_date == TOMORROW, Order.status != OrderStatus.CANCELLED))
    assert Decimal(str(series[-1]["amount"])) == expected
    assert series[-1]["label"].split()[1] == str(TOMORROW.day)


def test_top_products_sorted(db):
    top = an.top_products(db, TODAY - timedelta(days=6), TODAY)
    assert 0 < len(top) <= 5
    assert [t["qty"] for t in top] == sorted((t["qty"] for t in top), reverse=True)


def test_period_summary_profit(db):
    s = an.period_summary(db, TODAY - timedelta(days=6), TODAY)
    assert s["revenue"] > 0 and s["cost"] > 0
    assert s["profit"] == s["revenue"] - s["cost"]
    assert 30 < s["margin"] < 70    # себестоимость по ТТК даёт реалистичную маржу


def test_dashboard_page_has_chart_and_top(admin_client):
    r = admin_client.get("/admin")
    assert r.status_code == 200
    for text in ("dashboardChart", "chart.umd.min.js", "Топ-5 позиций", "Итоги 7 дней", "Валовая прибыль",
                 "к прошлой неделе"):
        assert text in r.text


# ----------------------------- Экспорт -----------------------------

KINDS = ["procurement", "production", "route"]


@pytest.mark.parametrize("kind", KINDS)
def test_export_xlsx(admin_client, kind):
    r = admin_client.get(f"/admin/export/{kind}.xlsx?date={TOMORROW}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert f"{TOMORROW.isoformat()}.xlsx" in r.headers["content-disposition"]
    wb = load_workbook(BytesIO(r.content))
    assert wb.active["A1"].value.startswith("BULO")


@pytest.mark.parametrize("kind", KINDS)
def test_export_pdf(admin_client, kind):
    r = admin_client.get(f"/admin/export/{kind}.pdf?date={TOMORROW}")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and b"/FontFile2" in r.content


def test_production_xlsx_content(admin_client, db):
    wb = load_workbook(BytesIO(admin_client.get(f"/admin/export/production.xlsx?date={TOMORROW}").content))
    assert wb.sheetnames == ["Сводка", "По сетям", "Матрица фасовки", "Маршрут доставки"]
    ws = wb["Сводка"]
    # Строки данных: от шапки таблицы до итоговой строки
    head = next(r for r in range(1, 20) if ws.cell(r, 2).value == "Изделие")
    qty = {}
    r = head + 1
    while ws.cell(r, 2).value and ws.cell(r, 2).value != "ИТОГО за смену":
        qty[ws.cell(r, 2).value] = ws.cell(r, 4).value
        r += 1
    expected = dict(db.execute(
        select(OrderItem.product_name, func.sum(OrderItem.quantity)).join(Order)
        .where(Order.delivery_date == TOMORROW, Order.status != OrderStatus.CANCELLED)
        .group_by(OrderItem.product_name)).all())
    assert qty == expected
    assert ws.cell(r, 4).value.startswith("=SUM(")          # итог — формула Excel


def test_procurement_xlsx_content(admin_client):
    wb = load_workbook(BytesIO(admin_client.get(f"/admin/export/procurement.xlsx?date={TOMORROW}&safety=10").content))
    ws = wb["Закупка"]
    assert "10%" in ws["A3"].value
    head = next(r for r in range(1, 20) if ws.cell(r, 2).value == "Сырьё")
    first = head + 1
    assert ws.cell(first, 10).value == f"=H{first}*I{first}"   # сумма строки = докупить × цена
    assert ws.freeze_panes == f"A{head + 1}"
    assert "Разбивка по изделиям" in wb.sheetnames


def test_route_xlsx_in_route_order(admin_client):
    ws = load_workbook(BytesIO(admin_client.get(f"/admin/export/route.xlsx?date={TOMORROW}").content)).active
    head = next(r for r in range(1, 20) if ws.cell(r, 2).value == "Филиал")
    numbers = []
    r = head + 1
    while isinstance(ws.cell(r, 1).value, int):
        numbers.append(ws.cell(r, 1).value)
        r += 1
    assert numbers == sorted(numbers) and len(numbers) >= 3
    assert ws.cell(head, 10).value == "Подпись получателя"


def test_export_empty_date_still_works(admin_client):
    day = TODAY + timedelta(days=90)
    for kind in KINDS:
        for ext in ("xlsx", "pdf"):
            assert admin_client.get(f"/admin/export/{kind}.{ext}?date={day}").status_code == 200


def test_export_errors_and_access(admin_client, partner_client, client):
    assert admin_client.get("/admin/export/unknown.pdf").status_code == 404
    assert admin_client.get("/admin/export/route.docx").status_code == 404
    assert admin_client.get("/admin/export/procurement.pdf?safety=99").status_code == 422
    assert partner_client.get(f"/admin/export/route.pdf?date={TOMORROW}").status_code == 403
    assert client.get("/admin/export/route.pdf").headers["location"] == "/login"


# ----------------------------- Списания по точкам -----------------------------

def test_write_offs_exports(workshop_client):
    frm, to = TODAY - timedelta(days=6), TODAY
    for ext in ("xlsx", "pdf"):
        r = workshop_client.get(f"/admin/export/write-offs.{ext}?date_from={frm}&date_to={to}")
        assert r.status_code == 200 and f"BULO_spisaniya_{to}" in r.headers["content-disposition"]
    wb = load_workbook(BytesIO(workshop_client.get(
        f"/admin/export/write-offs.xlsx?date_from={frm}&date_to={to}").content))
    assert wb.sheetnames == ["Списания", "Итоги"]
    head = next(r for r in range(1, 20) if wb["Списания"].cell(r, 3).value == "Филиал")
    assert wb["Списания"].cell(head + 1, 4).value          # есть строки списаний


def test_dashboard_shows_branch_status(director_client):
    html = director_client.get("/admin").text
    assert "Статус точек на" in html and "Точек с заказом" in html and "Неро · Мира" in html
