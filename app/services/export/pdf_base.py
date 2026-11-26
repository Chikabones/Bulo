"""
Общая основа PDF-документов BULO (ReportLab): шрифты с кириллицей,
фирменные цвета, стили текста, шапка и подвал страницы.

Шрифт ищется по цепочке (первый найденный):
  1) app/static/fonts/DejaVuSans.ttf (+ -Bold) — можно положить свой шрифт в проект;
  2) Arial из Windows (C:/Windows/Fonts);
  3) DejaVu Sans из Linux (/usr/share/fonts/...);
  4) Arial из macOS.
Встроенные шрифты PDF (Helvetica) кириллицу не поддерживают — поэтому TTF обязателен.
"""
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from app.config import BASE_DIR, settings

# ---------- Фирменные цвета ----------
ORANGE = colors.HexColor("#F26A1B")
ORANGE_50 = colors.HexColor("#FFF3EA")
HONEY = colors.HexColor("#FFC83D")
INK = colors.HexColor("#1F1A17")
INK_MUTED = colors.HexColor("#6B6159")
LINE = colors.HexColor("#EADFD2")
ZEBRA = colors.HexColor("#FFFBF5")

FONT = "BuloSans"
FONT_BOLD = "BuloSans-Bold"

_FONT_CANDIDATES = [
    (BASE_DIR / "app/static/fonts/DejaVuSans.ttf", BASE_DIR / "app/static/fonts/DejaVuSans-Bold.ttf"),
    (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
    (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
    (Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf")),
    (Path("/Library/Fonts/Arial.ttf"), Path("/Library/Fonts/Arial Bold.ttf")),
    (Path("/System/Library/Fonts/Supplemental/Arial.ttf"), Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")),
]

_registered = False


def register_fonts() -> None:
    """Регистрирует шрифт с кириллицей в ReportLab (один раз за запуск)."""
    global _registered
    if _registered:
        return
    for regular, bold in _FONT_CANDIDATES:
        if regular.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont(FONT, str(regular)))
            pdfmetrics.registerFont(TTFont(FONT_BOLD, str(bold)))
            pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT, boldItalic=FONT_BOLD)
            _registered = True
            return
    raise RuntimeError(
        "Не найден шрифт с кириллицей для PDF. Положите DejaVuSans.ttf и DejaVuSans-Bold.ttf "
        "в папку app/static/fonts/"
    )


def styles() -> dict[str, ParagraphStyle]:
    """Набор стилей абзацев для документов."""
    register_fonts()
    base = dict(fontName=FONT, textColor=INK, leading=13, fontSize=9.5)
    return {
        "title": ParagraphStyle("title", **{**base, "fontName": FONT_BOLD, "fontSize": 17, "leading": 21}),
        "subtitle": ParagraphStyle("subtitle", **{**base, "textColor": INK_MUTED, "fontSize": 9.5}),
        "label": ParagraphStyle("label", **{**base, "fontName": FONT_BOLD, "fontSize": 7.5, "textColor": INK_MUTED,
                                            "leading": 10}),
        "body": ParagraphStyle("body", **base),
        "bold": ParagraphStyle("bold", **{**base, "fontName": FONT_BOLD}),
        "small": ParagraphStyle("small", **{**base, "fontSize": 8, "leading": 10.5, "textColor": INK_MUTED}),
        "cell": ParagraphStyle("cell", **{**base, "fontSize": 9, "leading": 11.5}),
        "cell_r": ParagraphStyle("cell_r", **{**base, "fontSize": 9, "leading": 11.5, "alignment": TA_RIGHT}),
        "th": ParagraphStyle("th", **{**base, "fontName": FONT_BOLD, "fontSize": 7.5, "leading": 10,
                                      "textColor": colors.white, "alignment": TA_LEFT}),
        "th_r": ParagraphStyle("th_r", **{**base, "fontName": FONT_BOLD, "fontSize": 7.5, "leading": 10,
                                          "textColor": colors.white, "alignment": TA_RIGHT}),
        "total": ParagraphStyle("total", **{**base, "fontName": FONT_BOLD, "fontSize": 12, "leading": 15,
                                            "alignment": TA_RIGHT}),
    }


def draw_logo(canvas, x: float, y: float, size: float = 11 * mm) -> None:
    """Знак BULO: оранжевый скруглённый квадрат со спиралью синнабона + словесный знак."""
    canvas.saveState()
    canvas.setFillColor(ORANGE)
    canvas.roundRect(x, y, size, size, size * 0.28, stroke=0, fill=1)
    # Спираль: дуги убывающего радиуса
    canvas.setStrokeColor(colors.white)
    canvas.setLineWidth(size * 0.07)
    canvas.setLineCap(1)
    cx, cy = x + size / 2, y + size / 2
    r = size * 0.3
    for i, start in enumerate((90, 270, 90)):
        rr = r * (1 - i * 0.3)
        canvas.arc(cx - rr, cy - rr, cx + rr, cy + rr, startAng=start, extent=180)
    canvas.setFillColor(INK)
    canvas.setFont(FONT_BOLD, size * 0.62)
    canvas.drawString(x + size + 3 * mm, y + size * 0.27, "B U L O")
    canvas.restoreState()


def page_decor(title: str):
    """
    Возвращает функцию отрисовки шапки и подвала для каждой страницы.
    Шапка: тонкая оранжево-медовая полоса + логотип и реквизиты цеха.
    Подвал: дата формирования по Бишкеку и номер страницы.
    """
    generated = datetime.now(settings.tz).strftime("%d.%m.%Y %H:%M")

    def draw(canvas, doc):
        register_fonts()
        w, h = doc.pagesize
        canvas.saveState()
        # Фирменная полоса сверху: оранжевый → медовый
        canvas.setFillColor(ORANGE)
        canvas.rect(0, h - 4 * mm, w * 0.7, 4 * mm, stroke=0, fill=1)
        canvas.setFillColor(HONEY)
        canvas.rect(w * 0.7, h - 4 * mm, w * 0.3, 4 * mm, stroke=0, fill=1)

        draw_logo(canvas, doc.leftMargin, h - 22 * mm)
        canvas.setFont(FONT, 8)
        canvas.setFillColor(INK_MUTED)
        right = w - doc.rightMargin
        canvas.drawRightString(right, h - 14 * mm, settings.supplier_name)
        canvas.drawRightString(right, h - 18 * mm, f"{settings.supplier_address} · {settings.supplier_phone}")

        # Подвал
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.6)
        canvas.line(doc.leftMargin, 14 * mm, right, 14 * mm)
        canvas.setFont(FONT, 7.5)
        canvas.drawString(doc.leftMargin, 9.5 * mm, f"{title} · сформировано {generated} (Бишкек, UTC+6)")
        canvas.drawRightString(right, 9.5 * mm, f"Стр. {doc.page}")
        canvas.restoreState()

    return draw


def money_pdf(value, decimals: int = 2) -> str:
    """Сумма для документов: «10 975,00» (без подписи валюты — она в заголовке столбца)."""
    text = f"{float(value):,.{decimals}f}"
    return text.replace(",", " ").replace(".", ",")
