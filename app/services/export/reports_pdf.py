"""
PDF-документы цеха (ReportLab): лист закупки, производственный лист, маршрутный лист.
Общая основа (шрифт с кириллицей, шапка/подвал, цвета) — в pdf_base.py.
"""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.config import settings
from app.core.formatting import phone
from app.services.export.pdf_base import (
    INK, INK_MUTED, LINE, ORANGE, ORANGE_50, ZEBRA, money_pdf, page_decor, register_fonts, styles,
)


BUY_FILL = colors.HexColor("#FFE3D0")


def _esc(t) -> str:
    return str(t if t is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _doc(buf, title: str, land: bool = False) -> SimpleDocTemplate:
    return SimpleDocTemplate(buf, pagesize=landscape(A4) if land else A4, title=title,
                             author=settings.supplier_name, leftMargin=14 * mm, rightMargin=14 * mm,
                             topMargin=30 * mm, bottomMargin=20 * mm)


def _qty(v: float, unit: str) -> str:
    """Количество: штуки — целые, кг и л — до граммов, без лишних нулей."""
    if unit == "pcs":
        return f"{v:,.0f}".replace(",", " ")
    text = f"{v:,.3f}".replace(",", " ").replace(".", ",").rstrip("0").rstrip(",")
    return text or "0"


def _table(rows: list, widths: list, _right_cols: set[int], zebra: bool = True, total: bool = True,
           extra: list | None = None) -> Table:
    """Таблица в фирменном стиле: тёмная шапка, зебра, итоговая строка с оранжевой линией."""
    t = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.3 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.3 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, LINE),
    ]
    end = len(rows) - 1 if total else len(rows)
    if zebra:
        style += [("BACKGROUND", (0, r), (-1, r), ZEBRA) for r in range(2, end, 2)]
    if total:
        style += [("BACKGROUND", (0, -1), (-1, -1), ORANGE_50), ("LINEABOVE", (0, -1), (-1, -1), 1.2, ORANGE)]
    t.setStyle(TableStyle(style + (extra or [])))
    return t


def _p(text, st) -> Paragraph:
    return Paragraph(_esc(text), st)


def _signatures(st, labels: list[str], width: float) -> Table:
    def one(label):
        return [Paragraph(label.upper(), st["label"]), Spacer(1, 8 * mm),
                Table([[""]], colWidths=[width / len(labels) - 14 * mm],
                      style=[("LINEBELOW", (0, 0), (-1, -1), 0.6, INK_MUTED)]),
                Spacer(1, 1 * mm), Paragraph("подпись / ФИО", st["small"])]
    t = Table([[one(lbl) for lbl in labels]], colWidths=[width / len(labels)] * len(labels))
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return KeepTogether([Spacer(1, 12 * mm), t])


# ============================= Лист закупки =============================

def procurement_pdf(calc: dict) -> bytes:
    register_fonts()
    st = styles()
    buf = BytesIO()
    title = f"Лист закупки сырья на {calc['date_human']}"
    doc = _doc(buf, title, land=True)
    cur = settings.currency_label
    story = [
        Paragraph(title, st["title"]), Spacer(1, 1.5 * mm),
        Paragraph(f"Заказов: <b>{calc['orders']}</b> · выпечки: <b>{calc['pieces']} шт</b> · "
                  f"страховой запас: <b>{calc['safety_percent']:g}%</b> · сырьё на весь план: "
                  f"<b>{money_pdf(calc['totals']['need_cost'])} {cur}</b>", st["subtitle"]),
        Spacer(1, 6 * mm),
    ]
    head = ["№", "Сырьё", "Ед.", "Расход по ТТК", "+ запас", "Нужно", "На складе", "Докупить",
            f"Цена, {cur}", f"Сумма, {cur}"]
    rows = [[Paragraph(h, st["th_r"] if i >= 3 else st["th"]) for i, h in enumerate(head)]]
    data = sorted(calc["rows"], key=lambda r: (r["enough"], r["name"]))
    buy_rows = []
    for i, r in enumerate(data, 1):
        u = r["unit"]
        rows.append([
            _p(i, st["cell"]), Paragraph(f"<b>{_esc(r['name'])}</b>", st["cell"]), _p(r["unit_label"], st["cell"]),
            _p(_qty(r["base"], u), st["cell_r"]), _p("+" + _qty(r["safety"], u), st["cell_r"]),
            _p(_qty(r["need"], u), st["cell_r"]), _p(_qty(r["stock"], u), st["cell_r"]),
            Paragraph(f"<b>{_qty(r['to_buy'], u)}</b>" if not r["enough"] else "хватает", st["cell_r"]),
            _p(money_pdf(r["price"]), st["cell_r"]), _p(money_pdf(r["budget"]), st["cell_r"]),
        ])
        if not r["enough"]:
            buy_rows.append(i)
    rows.append(["", Paragraph("<b>Итого к закупке</b>", st["cell"]), "", "", "", "", "", "", "",
                 Paragraph(f"<b>{money_pdf(calc['totals']['budget'])}</b>", st["cell_r"])])
    w = doc.width
    widths = [9 * mm, None, 12 * mm, 26 * mm, 22 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm, 30 * mm]
    widths[1] = w - sum(x for x in widths if x)
    extra = [("BACKGROUND", (7, r), (7, r), BUY_FILL) for r in buy_rows]  # подсветка «докупить»
    story.append(_table(rows, widths, set(), extra=extra))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"К закупке {calc['totals']['to_buy_count']} из {calc['totals']['ingredients']} позиций сырья на сумму "
        f"<b>{money_pdf(calc['totals']['budget'])} {cur}</b>.", st["body"]))
    if calc["no_recipe"]:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(f"<font color='#D8432F'><b>Внимание:</b> нет ТТК, сырьё не посчитано — "
                               f"{_esc(', '.join(calc['no_recipe']))}</font>", st["body"]))
    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph("Расход = количество в ТТК ÷ выход × заказано шт × (1 + потери%). "
                           "Нужно = расход × (1 + запас%). Докупить = нужно − остаток на складе.", st["small"]))
    story.append(_signatures(st, ["Составил (технолог)", "Принял (снабженец)"], w))
    doc.build(story, onFirstPage=page_decor(title), onLaterPages=page_decor(title))
    return buf.getvalue()


# ============================= Производственный лист =============================

def production_pdf(plan: dict) -> bytes:
    """Сводка по позициям (стр. 1) и матрица фасовки по кофейням (стр. 2), альбомная ориентация."""
    register_fonts()
    st = styles()
    buf = BytesIO()
    title = f"Производственный лист на {plan['date_human']}"
    doc = _doc(buf, title, land=True)
    t = plan["totals"]
    story = [
        Paragraph(title, st["title"]), Spacer(1, 1.5 * mm),
        Paragraph(f"Заказов: <b>{t['orders']}</b> · кофеен: <b>{t['partners']}</b> · выпечки: <b>{t['pieces']} шт</b> · "
                  f"вес готовой продукции: <b>{str(t['weight_kg']).replace('.', ',')} кг</b>"
                  + (" · <font color='#B44409'>приём заказов ещё открыт — план может измениться</font>"
                     if plan["intake_open"] else ""), st["subtitle"]),
        Spacer(1, 6 * mm),
        Paragraph("СВОДКА ПО ПОЗИЦИЯМ", st["label"]), Spacer(1, 2 * mm),
    ]
    head = ["№", "Изделие", "Категория", "Испечь, шт", "Вес партии, кг", "Заказов", "Отметка"]
    rows = [[Paragraph(h, st["th_r"] if 3 <= i <= 5 else st["th"]) for i, h in enumerate(head)]]
    for i, r in enumerate(plan["summary"], 1):
        rows.append([_p(i, st["cell"]), Paragraph(f"<b>{_esc(r['name'])}</b>", st["cell"]), _p(r["category"], st["cell"]),
                     Paragraph(f"<font size='12'><b>{r['qty']}</b></font>", st["cell_r"]),
                     _p(str(r["weight_kg"]).replace(".", ","), st["cell_r"]), _p(r["orders"], st["cell_r"]), ""])  # пустая клетка — отметка пекаря ручкой
    rows.append(["", Paragraph("<b>Итого за смену</b>", st["cell"]), "",
                 Paragraph(f"<font size='12'><b>{t['pieces']}</b></font>", st["cell_r"]),
                 Paragraph(f"<b>{str(t['weight_kg']).replace('.', ',')}</b>", st["cell_r"]),
                 Paragraph(f"<b>{t['orders']}</b>", st["cell_r"]), ""])
    w = doc.width
    widths = [9 * mm, None, 36 * mm, 28 * mm, 32 * mm, 22 * mm, 22 * mm]
    widths[1] = w - sum(x for x in widths if x)
    story.append(_table(rows, widths, set(), extra=[("BOX", (6, 1), (6, -2), 0.6, INK_MUTED),
                                                    ("INNERGRID", (6, 1), (6, -2), 0.6, INK_MUTED)]))
    story.append(_signatures(st, ["Старший пекарь", "Технолог"], w))

    # ---------- Матрица ----------
    m = plan["matrix"]
    if m["partners"]:
        story += [PageBreak(), Paragraph(f"Матрица фасовки на {plan['date_human']}", st["title"]), Spacer(1, 1.5 * mm),
                  Paragraph("Строки — выпечка, столбцы — кофейни в порядке маршрута курьера, на пересечении — штук в коробку.",
                            st["subtitle"]), Spacer(1, 6 * mm)]
        head = [Paragraph("Изделие", st["th"])] + [
            Paragraph(f"№{p['route_order']} {_esc(p['name'])}", st["th_r"]) for p in m["partners"]
        ] + [Paragraph("Всего", st["th_r"])]
        rows = [head]
        for r in m["rows"]:
            rows.append([Paragraph(f"<b>{_esc(r['name'])}</b>", st["cell"])]
                        + [Paragraph(f"<b>{q}</b>" if q else "—", st["cell_r"]) for q in r["cells"]]
                        + [Paragraph(f"<b>{r['total']}</b>", st["cell_r"])])
        rows.append([Paragraph("<b>Коробок / штук</b>", st["cell"])]
                    + [Paragraph(f"<b>{c}</b>", st["cell_r"]) for c in m["col_totals"]]
                    + [Paragraph(f"<b>{m['grand_total']}</b>", st["cell_r"])])
        first = 60 * mm
        other = (w - first) / (len(m["partners"]) + 1)
        extra = [("BACKGROUND", (-1, 1), (-1, -2), ORANGE_50), ("LINEAFTER", (0, 0), (0, -1), 0.6, LINE)]
        story.append(_table(rows, [first] + [other] * (len(m["partners"]) + 1), set(), extra=extra))
    doc.build(story, onFirstPage=page_decor(title), onLaterPages=page_decor(title))
    return buf.getvalue()


# ============================= Маршрутный лист =============================

def route_pdf(plan: dict) -> bytes:
    register_fonts()
    st = styles()
    buf = BytesIO()
    title = f"Маршрутный лист доставки на {plan['date_human']}"
    doc = _doc(buf, title, land=True)
    cur = settings.currency_label
    t = plan["totals"]
    story = [
        Paragraph(title, st["title"]), Spacer(1, 1.5 * mm),
        Paragraph(f"Точек доставки: <b>{t['partners']}</b> · выпечки: <b>{t['pieces']} шт</b> · "
                  f"на сумму <b>{money_pdf(t['amount'])} {cur}</b> · порядок объезда — по номеру", st["subtitle"]),
        Spacer(1, 6 * mm),
    ]
    head = ["№", "Кофейня и адрес", "Контакт", "Заказ", "Штук", f"Сумма, {cur}", "Комментарий", "Время", "Подпись"]
    rows = [[Paragraph(h, st["th_r"] if h in ("Штук", f"Сумма, {cur}") else st["th"]) for h in head]]
    for o in sorted(plan["orders"], key=lambda x: x["route_order"]):
        addr = f"<b>{_esc(o['partner'])}</b><br/>{_esc(o['address'])}"
        if o["delivery_notes"]:
            addr += f"<br/><font color='#6B6159' size='8'>{_esc(o['delivery_notes'])}</font>"
        rows.append([
            Paragraph(f"<font size='12'><b>{o['route_order']}</b></font>", st["cell"]),
            Paragraph(addr, st["cell"]), _p(phone(o["phone"]), st["cell"]), _p(o["number"], st["cell"]),
            Paragraph(f"<b>{o['total_items']}</b>", st["cell_r"]), _p(money_pdf(o["total_amount"]), st["cell_r"]),
            _p(o["comment"] or "—", st["small"]), "", "",
        ])
    rows.append(["", Paragraph("<b>Итого</b>", st["cell"]), "", "", Paragraph(f"<b>{t['pieces']}</b>", st["cell_r"]),
                 Paragraph(f"<b>{money_pdf(t['amount'])}</b>", st["cell_r"]), "", "", ""])
    w = doc.width
    widths = [11 * mm, None, 32 * mm, 34 * mm, 16 * mm, 26 * mm, 48 * mm, 18 * mm, 30 * mm]
    widths[1] = w - sum(x for x in widths if x)
    extra = [("LINEAFTER", (6, 1), (7, -2), 0.5, LINE), ("BOTTOMPADDING", (0, 1), (-1, -2), 4 * mm),
             ("TOPPADDING", (0, 1), (-1, -2), 4 * mm)]
    story.append(_table(rows, widths, set(), extra=extra))
    story.append(_signatures(st, ["Выдал (цех BULO)", "Принял к доставке (курьер)"], w))
    doc.build(story, onFirstPage=page_decor(title), onLaterPages=page_decor(title))
    return buf.getvalue()
