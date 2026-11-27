"""
Экспорт документов цеха в Excel (.xlsx) через openpyxl.

  • Лист закупки сырья  — для снабженца;
  • Производственный лист — сводка по позициям, матрица по кофейням и маршрут (3 листа);
  • Маршрутный лист доставки — для курьера.

Итоговые строки — это формулы Excel (=СУММ), поэтому таблицу можно править
вручную, и итоги пересчитаются сами. Все листы готовы к печати: альбомная
ориентация, вписывание по ширине, закреплённая шапка, автофильтр.
"""
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.config import settings
from app.core.formatting import phone

# ---------- Фирменный стиль ----------
ORANGE, ORANGE_50, HONEY_50 = "F26A1B", "FFF3EA", "FFF7DB"
INK, MUTED, LINE, ZEBRA = "1F1A17", "6B6159", "EADFD2", "FFFBF5"

F_TITLE = Font(name="Arial", size=16, bold=True, color=INK)
F_SUB = Font(name="Arial", size=10, color=MUTED)
F_HEAD = Font(name="Arial", size=9, bold=True, color="FFFFFF")
F_CELL = Font(name="Arial", size=10, color=INK)
F_BOLD = Font(name="Arial", size=10, bold=True, color=INK)
F_TOTAL = Font(name="Arial", size=11, bold=True, color=INK)
F_BRAND = Font(name="Arial", size=11, bold=True, color=ORANGE)

FILL_HEAD = PatternFill("solid", fgColor=INK)
FILL_TOTAL = PatternFill("solid", fgColor=ORANGE_50)
FILL_ZEBRA = PatternFill("solid", fgColor=ZEBRA)
FILL_BUY = PatternFill("solid", fgColor="FFE3D0")
FILL_INFO = PatternFill("solid", fgColor=HONEY_50)

THIN = Side(style="thin", color=LINE)
B_CELL = Border(bottom=THIN)
B_TOTAL = Border(top=Side(style="medium", color=ORANGE))

FMT_MONEY = '#,##0.00'
FMT_INT = '#,##0'
FMT_QTY = '#,##0.000'
FMT_KG = '#,##0.00'


def _header_block(ws: Worksheet, title: str, subtitle: str, width: int) -> int:
    """Шапка документа: бренд, заголовок, подзаголовок. Возвращает номер следующей свободной строки."""
    ws["A1"] = "BULO · " + settings.supplier_name
    ws["A1"].font = F_BRAND
    ws["A2"] = title
    ws["A2"].font = F_TITLE
    ws["A3"] = subtitle
    ws["A3"].font = F_SUB
    generated = datetime.now(settings.tz).strftime("%d.%m.%Y %H:%M")
    ws.cell(row=1, column=width, value=f"Сформировано {generated} (Бишкек)").font = F_SUB
    ws.cell(row=1, column=width).alignment = Alignment(horizontal="right")
    ws.row_dimensions[2].height = 24
    return 5


def _table_header(ws: Worksheet, row: int, headers: list[str], right_from: int = 99) -> None:
    for col, text in enumerate(headers, 1):
        c = ws.cell(row=row, column=col, value=text)
        c.font, c.fill = F_HEAD, FILL_HEAD
        c.alignment = Alignment(horizontal="right" if col >= right_from else "left", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 30


def _style_row(ws: Worksheet, row: int, ncols: int, zebra: bool) -> None:
    for col in range(1, ncols + 1):
        c = ws.cell(row=row, column=col)
        if not (c.font and c.font.b):  # жирный шрифт, заданный раньше, не перетираем
            c.font = F_CELL
        c.border = B_CELL
        if zebra:
            c.fill = FILL_ZEBRA
        c.alignment = Alignment(vertical="center", wrap_text=isinstance(c.value, str) and len(c.value) > 40)


def _total_row(ws: Worksheet, row: int, ncols: int) -> None:
    for col in range(1, ncols + 1):
        c = ws.cell(row=row, column=col)
        c.font, c.fill, c.border = F_TOTAL, FILL_TOTAL, B_TOTAL
    ws.row_dimensions[row].height = 22


def _widths(ws: Worksheet, widths: list[float]) -> None:
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _print_setup(ws: Worksheet, header_row: int, landscape: bool = True) -> None:
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{header_row}:{header_row}"
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    ws.sheet_view.showGridLines = False


def _signature(ws: Worksheet, row: int, labels: list[str]) -> None:
    for i, label in enumerate(labels):
        c = ws.cell(row=row + i * 2, column=1, value=f"{label}: ______________________   /  ______________")
        c.font = F_SUB


def _save(wb: Workbook) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================= Лист закупки =============================

def procurement_xlsx(calc: dict) -> bytes:
    """Лист закупки сырья (результат procurement_service.calculate)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Закупка"
    cur = settings.currency_label
    headers = ["№", "Сырьё", "Ед.", "Расход по ТТК", "Страховой запас", "Нужно", "Есть на складе",
               "Докупить", f"Цена, {cur}", f"Сумма, {cur}"]
    n = len(headers)
    row = _header_block(ws, f"Лист закупки сырья на {calc['date_human']}",
                        f"Заказов: {calc['orders']} · выпечки: {calc['pieces']} шт · "
                        f"страховой запас: {calc['safety_percent']:g}%", n)
    head = row
    _table_header(ws, head, headers, right_from=4)

    rows = sorted(calc["rows"], key=lambda r: (r["enough"], r["name"]))  # сначала то, что нужно купить
    for i, r in enumerate(rows, 1):
        rr = head + i
        values = [i, r["name"], r["unit_label"], r["base"], r["safety"], r["need"], r["stock"],
                  r["to_buy"], r["price"], None]
        for col, v in enumerate(values, 1):
            ws.cell(row=rr, column=col, value=v)
        ws.cell(row=rr, column=10, value=f"=H{rr}*I{rr}")         # сумма — формулой
        _style_row(ws, rr, n, zebra=i % 2 == 0)
        fmt = FMT_INT if r["unit"] == "pcs" else FMT_QTY
        for col in (4, 5, 6, 7, 8):
            ws.cell(row=rr, column=col).number_format = fmt
        ws.cell(row=rr, column=9).number_format = FMT_MONEY
        ws.cell(row=rr, column=10).number_format = FMT_MONEY
        ws.cell(row=rr, column=2).font = F_BOLD
        if not r["enough"]:
            ws.cell(row=rr, column=8).fill = FILL_BUY
            ws.cell(row=rr, column=8).font = F_BOLD

    last = head + len(rows)
    total = last + 1
    ws.cell(row=total, column=2, value="ИТОГО к закупке")
    ws.cell(row=total, column=10, value=f"=SUM(J{head + 1}:J{last})" if rows else 0)
    ws.cell(row=total, column=10).number_format = FMT_MONEY + f' "{cur}"'
    _total_row(ws, total, n)

    if calc["no_recipe"]:
        c = ws.cell(row=total + 2, column=2, value="Внимание: нет ТТК, сырьё не посчитано — " + ", ".join(calc["no_recipe"]))
        c.font, c.fill = F_BOLD, FILL_INFO
    _signature(ws, total + 4, ["Составил (технолог)", "Принял (снабженец)"])
    _widths(ws, [5, 30, 6, 14, 14, 12, 14, 12, 12, 14])
    ws.auto_filter.ref = f"A{head}:J{last}" if rows else None
    _print_setup(ws, head)

    # ---------- Лист 2: разбивка по изделиям ----------
    ws2 = wb.create_sheet("Разбивка по изделиям")
    row = _header_block(ws2, "На что идёт сырьё", f"Доставка {calc['date_human']}", 5)
    _table_header(ws2, row, ["Сырьё", "Изделие", "Ед.", "Расход", "Доля, %"], right_from=4)
    r_i = row
    for r in calc["rows"]:
        for b in r["breakdown"]:
            r_i += 1
            for col, v in enumerate([r["name"], b["product"], r["unit_label"], b["amount"], b["share"]], 1):
                ws2.cell(row=r_i, column=col, value=v)
            _style_row(ws2, r_i, 5, zebra=r_i % 2 == 0)
            ws2.cell(row=r_i, column=4).number_format = FMT_QTY
    _widths(ws2, [30, 30, 6, 12, 10])
    _print_setup(ws2, row, landscape=False)
    return _save(wb)


# ============================= Производственный лист =============================

def _route_sheet(ws: Worksheet, plan: dict) -> None:
    cur = settings.currency_label
    headers = ["№", "Филиал", "Адрес доставки", "Примечание для курьера", "Телефон", "Заказ",
               "Штук", f"Сумма, {cur}", "Комментарий", "Подпись получателя"]
    n = len(headers)
    row = _header_block(ws, f"Маршрутный лист доставки на {plan['date_human']}",
                        f"Точек: {plan['totals']['partners']} · штук: {plan['totals']['pieces']} · "
                        "порядок объезда — по номеру маршрута", n)
    head = row
    _table_header(ws, head, headers, right_from=7)
    orders = sorted(plan["orders"], key=lambda o: o["route_order"])
    for i, o in enumerate(orders, 1):
        rr = head + i
        vals = [o["route_order"], o["partner"], o["address"], o["delivery_notes"], phone(o["phone"]),
                o["number"], o["total_items"], o["total_amount"], o["comment"], ""]
        for col, v in enumerate(vals, 1):
            ws.cell(row=rr, column=col, value=v)
        _style_row(ws, rr, n, zebra=i % 2 == 0)
        ws.cell(row=rr, column=2).font = F_BOLD
        ws.cell(row=rr, column=8).number_format = FMT_MONEY
        ws.row_dimensions[rr].height = 34   # место для подписи
    last = head + len(orders)
    total = last + 1
    ws.cell(row=total, column=2, value="ИТОГО")
    ws.cell(row=total, column=7, value=f"=SUM(G{head + 1}:G{last})" if orders else 0)
    ws.cell(row=total, column=8, value=f"=SUM(H{head + 1}:H{last})" if orders else 0)
    ws.cell(row=total, column=8).number_format = FMT_MONEY
    _total_row(ws, total, n)
    _signature(ws, total + 3, ["Выдал (цех)", "Курьер"])
    _widths(ws, [5, 24, 30, 28, 17, 18, 8, 13, 28, 20])
    _print_setup(ws, head)


def production_xlsx(plan: dict) -> bytes:
    """Производственный лист: сводка, по сетям, матрица фасовки, маршрут (результат production_service.plan)."""
    wb = Workbook()

    # ---------- Сводка по позициям ----------
    ws = wb.active
    ws.title = "Сводка"
    headers = ["№", "Изделие", "Категория", "Испечь, шт", "Вес партии, кг", "Заказов"]
    row = _header_block(ws, f"Производственный лист на {plan['date_human']}",
                        f"Заказов: {plan['totals']['orders']} · сетей: {plan['totals']['networks']} · "
                        f"филиалов: {plan['totals']['branches']} · "
                        f"выпечки: {plan['totals']['pieces']} шт", len(headers))
    head = row
    _table_header(ws, head, headers, right_from=4)
    for i, r in enumerate(plan["summary"], 1):
        rr = head + i
        for col, v in enumerate([i, r["name"], r["category"], r["qty"], r["weight_kg"], r["orders"]], 1):
            ws.cell(row=rr, column=col, value=v)
        _style_row(ws, rr, 6, zebra=i % 2 == 0)
        ws.cell(row=rr, column=2).font = F_BOLD
        ws.cell(row=rr, column=4).font = Font(name="Arial", size=12, bold=True, color=INK)
        ws.cell(row=rr, column=5).number_format = FMT_KG
    last = head + len(plan["summary"])
    total = last + 1
    ws.cell(row=total, column=2, value="ИТОГО за смену")
    if plan["summary"]:
        ws.cell(row=total, column=4, value=f"=SUM(D{head + 1}:D{last})")
        ws.cell(row=total, column=5, value=f"=SUM(E{head + 1}:E{last})").number_format = FMT_KG
    _total_row(ws, total, 6)
    _signature(ws, total + 3, ["Старший пекарь"])
    _widths(ws, [5, 32, 16, 13, 15, 10])
    _print_setup(ws, head, landscape=False)

    # ---------- По сетям ----------
    wn = wb.create_sheet("По сетям")
    headers = ["Сеть", "Филиал", "Статус заказа", "Штук"]
    row = _header_block(wn, f"Разбивка по сетям на {plan['date_human']}",
                        "Итог по каждой сети и её филиалам (включая новые точки)", len(headers))
    head = row
    _table_header(wn, head, headers, right_from=4)
    rr = head
    for n_ in plan["by_network"]:
        for b in n_["branches"]:
            rr += 1
            for col, v in enumerate([n_["network"], b["name"], b["status_label"], b["pieces"]], 1):
                wn.cell(row=rr, column=col, value=v)
            _style_row(wn, rr, 4, zebra=False)
        rr += 1
        wn.cell(row=rr, column=1, value=f"Итого {n_['network']}")
        wn.cell(row=rr, column=4, value=n_["pieces"])
        for col in range(1, 5):
            c = wn.cell(row=rr, column=col)
            c.font, c.fill = F_BOLD, FILL_TOTAL
    rr += 1
    wn.cell(row=rr, column=1, value="ИТОГО за смену")
    wn.cell(row=rr, column=4, value=plan["totals"]["pieces"])
    _total_row(wn, rr, 4)
    _widths(wn, [26, 30, 18, 10])
    _print_setup(wn, head, landscape=False)

    # ---------- Матрица фасовки (столбцы сгруппированы по сетям) ----------
    wm = wb.create_sheet("Матрица фасовки")
    cols = plan["matrix"]["columns"]
    headers = ["Изделие"] + [c["name"] for c in cols] + ["Всего"]
    n = len(headers)
    row = _header_block(wm, f"Матрица фасовки на {plan['date_human']}",
                        "Строки — выпечка, столбцы — филиалы (по сетям), на пересечении — штук в коробку", n)
    group_row, head = row, row + 1
    # Строка сетей над филиалами: объединённые ячейки по числу филиалов сети
    wm.cell(row=group_row, column=1, value="Сеть →").font = F_BOLD
    col = 2
    for g in plan["matrix"]["groups"]:
        c = wm.cell(row=group_row, column=col, value=g["network"])
        c.font, c.fill = F_BOLD, FILL_TOTAL
        c.alignment = Alignment(horizontal="center", vertical="center")
        if g["span"] > 1:
            wm.merge_cells(start_row=group_row, start_column=col, end_row=group_row, end_column=col + g["span"] - 1)
        col += g["span"]
    _table_header(wm, head, headers, right_from=2)
    for i, r in enumerate(plan["matrix"]["rows"], 1):
        rr = head + i
        wm.cell(row=rr, column=1, value=r["name"])
        for j, q in enumerate(r["cells"], 2):
            wm.cell(row=rr, column=j, value=q or None)
        last_col = get_column_letter(n - 1)
        wm.cell(row=rr, column=n, value=f"=SUM(B{rr}:{last_col}{rr})")
        _style_row(wm, rr, n, zebra=i % 2 == 0)
        wm.cell(row=rr, column=1).font = F_BOLD
        wm.cell(row=rr, column=n).font = F_BOLD
        wm.cell(row=rr, column=n).fill = FILL_TOTAL
        for j in range(2, n + 1):
            wm.cell(row=rr, column=j).alignment = Alignment(horizontal="center", vertical="center")
    last = head + len(plan["matrix"]["rows"])
    total = last + 1
    wm.cell(row=total, column=1, value="Коробок / штук")
    for j in range(2, n + 1):
        letter = get_column_letter(j)
        wm.cell(row=total, column=j, value=f"=SUM({letter}{head + 1}:{letter}{last})" if last > head else 0)
        wm.cell(row=total, column=j).alignment = Alignment(horizontal="center")
    _total_row(wm, total, n)
    _widths(wm, [32] + [16] * len(cols) + [10])
    _print_setup(wm, head)

    # ---------- Маршрут ----------
    _route_sheet(wb.create_sheet("Маршрут доставки"), plan)
    return _save(wb)


def route_xlsx(plan: dict) -> bytes:
    """Отдельный маршрутный лист для курьера."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Маршрут"
    _route_sheet(ws, plan)
    return _save(wb)


# ============================= Списания по точкам =============================

def write_offs_xlsx(data: dict) -> bytes:
    """Списания за период: все строки + итоги по позициям, филиалам и причинам (writeoff_service.report)."""
    cur = settings.currency_label
    wb = Workbook()
    ws = wb.active
    ws.title = "Списания"
    headers = ["Дата", "Сеть", "Филиал", "Позиция", "Кол-во", "Причина", f"Цена, {cur}", f"Сумма, {cur}",
               "Комментарий", "Отправил"]
    n = len(headers)
    t = data["totals"]
    head = _header_block(ws, f"Списания по точкам: {data['period_human']}",
                         f"Строк: {t['lines']} · филиалов: {t['branches']} · штук: {t['quantity']}", n)
    _table_header(ws, head, headers, right_from=5)
    for i, r in enumerate(data["rows"], 1):
        rr = head + i
        vals = [r["date"], r["network"], r["branch"], r["product"], r["quantity"], r["reason_label"],
                r["unit_price"], r["amount"], r["comment"], r["author"]]
        for col, v in enumerate(vals, 1):
            ws.cell(row=rr, column=col, value=v)
        _style_row(ws, rr, n, zebra=i % 2 == 0)
        ws.cell(row=rr, column=7).number_format = FMT_MONEY
        ws.cell(row=rr, column=8).number_format = FMT_MONEY
    last = head + len(data["rows"])
    total = last + 1
    ws.cell(row=total, column=1, value="ИТОГО")
    if data["rows"]:
        ws.cell(row=total, column=5, value=f"=SUM(E{head + 1}:E{last})")
        ws.cell(row=total, column=8, value=f"=SUM(H{head + 1}:H{last})").number_format = FMT_MONEY
    _total_row(ws, total, n)
    _widths(ws, [11, 18, 28, 28, 9, 22, 11, 12, 28, 20])
    if data["rows"]:
        ws.auto_filter.ref = f"A{head}:J{last}"
    _print_setup(ws, head)

    # ---------- Итоги ----------
    wt = wb.create_sheet("Итоги")
    row = _header_block(wt, "Итоги списаний", data["period_human"], 3)
    for title, key, name_key in (("По позициям", "by_product", "product"), ("По филиалам", "by_branch", "branch"),
                                 ("По причинам", "by_reason", "label")):
        wt.cell(row=row, column=1, value=title).font = F_TOTAL
        row += 1
        _table_header(wt, row, ["Название", "Штук", f"Сумма, {cur}"], right_from=2)
        for r in data[key]:
            row += 1
            for col, v in enumerate([r[name_key], r["quantity"], r["amount"]], 1):
                wt.cell(row=row, column=col, value=v)
            _style_row(wt, row, 3, zebra=False)
            wt.cell(row=row, column=3).number_format = FMT_MONEY
        row += 2
    _widths(wt, [36, 10, 14])
    return _save(wb)
