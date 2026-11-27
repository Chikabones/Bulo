"""
Скачивание документов цеха в один клик (цех и руководство).

    /admin/export/procurement.xlsx?date=2026-11-28&safety=5   — лист закупки сырья
    /admin/export/procurement.pdf?date=…&safety=…
    /admin/export/production.xlsx?date=…   — производственный лист (сводка + матрица + маршрут)
    /admin/export/production.pdf?date=…
    /admin/export/route.xlsx?date=…        — маршрутный лист для курьера
    /admin/export/route.pdf?date=…
    /admin/export/write-offs.xlsx?date_from=…&date_to=…&network_id=…&branch_id=…  — списания по точкам
    /admin/export/write-offs.pdf?…

Доступ: цех и руководство.
"""
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.deadline import now_local
from app.core.deps import require_staff
from app.database import get_db
from app.services import procurement_service, production_service, writeoff_service
from app.services.export import excel, reports_pdf

router = APIRouter(prefix="/admin/export", include_in_schema=False, dependencies=[Depends(require_staff)])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF = "application/pdf"

# Имена файлов — латиницей, чтобы корректно сохранялись в любом браузере и ОС
NAMES = {"procurement": "BULO_zakupka", "production": "BULO_proizvodstvo", "route": "BULO_marshrut",
         "write-offs": "BULO_spisaniya"}


def _file(content: bytes, kind: str, day: date, ext: str) -> Response:
    filename = f"{NAMES[kind]}_{day.isoformat()}.{ext}"
    return Response(content, media_type=XLSX if ext == "xlsx" else PDF, headers={
        "Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}",
    })


def _day(value: date | None) -> date:
    return value or (now_local().date() + timedelta(days=1))


@router.get("/{kind}.{ext}")
def export(kind: str, ext: str,
           day: date | None = Query(None, alias="date"),
           safety: Decimal = Query(Decimal("5"), ge=0, le=50),
           date_from: date | None = None, date_to: date | None = None,
           network_id: int | None = None, branch_id: int | None = None,
           db: Session = Depends(get_db)):
    if kind not in NAMES or ext not in ("xlsx", "pdf"):
        raise HTTPException(404, "Такого документа нет")
    if kind == "write-offs":
        # Списания по точкам за период (по умолчанию — сегодня)
        to = date_to or now_local().date()
        frm = date_from or to
        data = writeoff_service.report(db, frm, to, network_id, branch_id)
        content = excel.write_offs_xlsx(data) if ext == "xlsx" else reports_pdf.write_offs_pdf(data)
        return _file(content, kind, to, ext)
    d = _day(day)
    if kind == "procurement":
        data = procurement_service.calculate(db, d, safety)
        content = excel.procurement_xlsx(data) if ext == "xlsx" else reports_pdf.procurement_pdf(data)
    else:
        plan = production_service.plan(db, d)
        if kind == "production":
            content = excel.production_xlsx(plan) if ext == "xlsx" else reports_pdf.production_pdf(plan)
        else:
            content = excel.route_xlsx(plan) if ext == "xlsx" else reports_pdf.route_pdf(plan)
    return _file(content, kind, d, ext)
