"""
PDF-накладная на заказ кофейни.

Структура документа:
  • шапка с логотипом и реквизитами цеха;
  • заголовок «Расходная накладная № …» и дата доставки;
  • блоки «Поставщик» и «Получатель»;
  • таблица позиций (№, наименование, вес, кол-во, цена, сумма) и итог;
  • сумма прописью в сомах;
  • подписи «Отпустил / Получил».
"""
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.config import settings
from app.core.formatting import date_full, datetime_local, phone
from app.core.num2words_ru import amount_in_words
from app.models import Order, OrderStatus
from app.services.export.pdf_base import (
    INK, INK_MUTED, LINE, ORANGE, ORANGE_50, ZEBRA, money_pdf, page_decor, register_fonts, styles,
)


def _esc(text: str | None) -> str:
    """Экранирование для мини-разметки Paragraph (&, <, >)."""
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_invoice_pdf(order: Order) -> bytes:
    """Формирует PDF-накладную и возвращает её содержимое (bytes)."""
    register_fonts()
    st = styles()
    buf = BytesIO()
    title = f"Накладная № {order.number}"
    doc = SimpleDocTemplate(
        buf, pagesize=A4, title=title, author=settings.supplier_name,
        leftMargin=16 * mm, rightMargin=16 * mm, topMargin=30 * mm, bottomMargin=20 * mm,
    )
    width = doc.width
    p = order.branch
    story = []

    # ---------- Заголовок ----------
    story.append(Paragraph(f"Расходная накладная № {order.number}", st["title"]))
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph(
        f"Дата доставки: <b>{date_full(order.delivery_date)}</b> · заказ оформлен {datetime_local(order.created_at)}",
        st["subtitle"]))
    if order.status == OrderStatus.CANCELLED:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            f"<font color='#D8432F'><b>ЗАКАЗ ОТМЕНЁН</b></font> — {_esc(order.cancel_reason)}", st["bold"]))
    story.append(Spacer(1, 7 * mm))

    # ---------- Поставщик / Получатель ----------
    def party(label: str, lines: list[str]) -> list:
        return [Paragraph(label.upper(), st["label"]), Spacer(1, 1.5 * mm)] + [
            Paragraph(line, st["bold"] if i == 0 else st["body"]) for i, line in enumerate(lines)
        ]

    supplier = party("Поставщик", [_esc(settings.supplier_name), _esc(settings.supplier_address),
                                   f"Тел.: {_esc(settings.supplier_phone)}"])
    recipient_lines = [_esc(p.legal_name or p.display_name)]
    if p.legal_name:
        recipient_lines.append(_esc(p.display_name))
    contact = f"{_esc(p.contact_person)}, " if p.contact_person else ""
    recipient_lines += [_esc(p.address), f"{contact}{phone(p.phone)}"]
    recipient = party("Получатель", recipient_lines)

    parties = Table([[supplier, recipient]], colWidths=[width / 2 - 3 * mm, width / 2 + 3 * mm])
    parties.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), ZEBRA),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LINEAFTER", (0, 0), (0, 0), 0.6, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 4 * mm),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5 * mm),
    ]))
    story += [parties, Spacer(1, 7 * mm)]

    # ---------- Таблица позиций ----------
    cur = settings.currency_label
    header = [Paragraph("№", st["th"]), Paragraph("Наименование", st["th"]), Paragraph("Вес, г", st["th_r"]),
              Paragraph("Кол-во, шт", st["th_r"]), Paragraph(f"Цена, {cur}", st["th_r"]),
              Paragraph(f"Сумма, {cur}", st["th_r"])]
    rows = [header]
    for i, item in enumerate(order.items, 1):
        rows.append([
            Paragraph(str(i), st["cell"]),
            Paragraph(_esc(item.product_name), st["cell"]),
            Paragraph(str(item.product.weight_g) if item.product else "—", st["cell_r"]),
            Paragraph(str(item.quantity), st["cell_r"]),
            Paragraph(money_pdf(item.unit_price), st["cell_r"]),
            Paragraph(money_pdf(item.line_total), st["cell_r"]),
        ])
    rows.append(["", Paragraph("<b>Итого</b>", st["cell"]), "",
                 Paragraph(f"<b>{order.total_items}</b>", st["cell_r"]), "",
                 Paragraph(f"<b>{money_pdf(order.total_amount)}</b>", st["cell_r"])])

    col = [9 * mm, None, 17 * mm, 22 * mm, 25 * mm, 29 * mm]
    col[1] = width - sum(c for c in col if c)
    table = Table(rows, colWidths=col, repeatRows=1)
    zebra = [("BACKGROUND", (0, r), (-1, r), ZEBRA) for r in range(2, len(rows) - 1, 2)]
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.6 * mm), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.2 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 2.2 * mm),
        ("LINEBELOW", (0, 1), (-1, -2), 0.5, LINE),
        ("BACKGROUND", (0, -1), (-1, -1), ORANGE_50),
        ("LINEABOVE", (0, -1), (-1, -1), 1.2, ORANGE),
        *zebra,
    ]))
    story += [table, Spacer(1, 5 * mm)]

    # ---------- Итог и сумма прописью ----------
    story.append(Paragraph(f"К оплате: {money_pdf(order.total_amount)} {cur}", st["total"]))
    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(f"Сумма прописью: {amount_in_words(order.total_amount)}", st["small"]))
    if order.comment:
        story += [Spacer(1, 5 * mm), Paragraph("КОММЕНТАРИЙ К ЗАКАЗУ", st["label"]), Spacer(1, 1.2 * mm),
                  Paragraph(_esc(order.comment), st["body"])]
    story.append(Spacer(1, 16 * mm))

    # ---------- Подписи ----------
    def sign(label: str) -> list:
        return [Paragraph(label, st["label"]), Spacer(1, 9 * mm),
                Table([[""]], colWidths=[width / 2 - 12 * mm],
                      style=[("LINEBELOW", (0, 0), (-1, -1), 0.6, INK_MUTED)]),
                Spacer(1, 1 * mm), Paragraph("подпись / ФИО", st["small"])]

    signs = Table([[sign("ОТПУСТИЛ (ЦЕХ BULO)"), sign("ПОЛУЧИЛ (КОФЕЙНЯ)")]], colWidths=[width / 2] * 2)
    signs.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story.append(signs)

    doc.build(story, onFirstPage=page_decor(title), onLaterPages=page_decor(title))
    return buf.getvalue()


def invoice_filename(order: Order) -> str:
    return f"BULO_nakladnaya_{order.number}.pdf"

