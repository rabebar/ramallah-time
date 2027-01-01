"""The invoice as a one-page PDF to share with the customer.

The page is as long as the invoice needs: it is read on a phone, and an A4 page would leave most of the screen empty.
"""
import io
import re
from pathlib import Path

from flex_dryclean.labels import new_pdf

FONTS = Path(__file__).with_name("fonts")
FLEX_LOGO = Path(__file__).with_name("static") / "flex-invoice.png"
WIDTH, SIDE = 148, 10  # mm
INNER = WIDTH - 2 * SIDE
NAVY, BLUE, PALE, LINE, GRAY = (13, 58, 82), (12, 98, 131), (233, 241, 245), (196, 210, 218), (84, 104, 116)
COLUMNS = (57, 27, 19, 25)  # service, quantity, price, total: from the right


def _write(pdf, x, y, w, h, text, size, color=NAVY, bold=False, align="R", ltr=False):
    pdf.set_text_shaping(True, direction="ltr" if ltr else "rtl")
    pdf.set_font("Name" if bold else "Text", size=size)
    pdf.set_text_color(*color)
    pdf.set_xy(x, y)
    pdf.cell(w, h, str(text), align=align)


def _wrap(pdf, text, width, size, bold=False):
    """Lines that fit the width; a word longer than the line is cut."""
    pdf.set_text_shaping(True, direction="rtl")
    pdf.set_font("Name" if bold else "Text", size=size)
    lines = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split():
            while pdf.get_string_width(word) > width:
                cut = len(word)
                while cut > 1 and pdf.get_string_width(word[:cut]) > width:
                    cut -= 1
                lines += [line, word[:cut]] if line else [word[:cut]]
                line, word = "", word[cut:]
            longer = f"{line} {word}".strip()
            if line and pdf.get_string_width(longer) > width:
                lines.append(line)
                line = word
            else:
                line = longer
        if line:
            lines.append(line)
    return lines


def _barcode(pdf, y, order_no):
    """The order's barcode, large enough to be read from the screen of the customer's phone."""
    import barcode

    modules = barcode.Code128(str(order_no)).build()[0]
    unit = min(0.7, INNER / (len(modules) + 20))  # 10 empty modules on each side
    x = (WIDTH - unit * len(modules)) / 2
    pdf.set_fill_color(0, 0, 0)
    for bar in re.finditer("1+", modules):
        pdf.rect(x + bar.start() * unit, y, len(bar.group()) * unit, 20, style="F")
    _write(pdf, SIDE, y + 21, INNER, 6, order_no, 12, bold=True, align="C", ltr=True)
    return y + 27


def _draw(pdf, data):
    """Draws from the top and returns where the invoice ends."""
    right = WIDTH - SIDE
    y = SIDE
    logo = io.BytesIO(data["logo"]) if data["logo"] else str(FLEX_LOGO)
    pdf.image(logo, x=(WIDTH - 50) / 2, y=y, w=50, h=20, keep_aspect_ratio=True)
    y += 23
    for line in _wrap(pdf, data["business"], INNER, 17, True):
        _write(pdf, SIDE, y, INNER, 8, line, 17, bold=True, align="C")
        y += 8
    if data["phone"]:
        _write(pdf, SIDE, y, INNER, 6, data["phone"], 11, GRAY, align="C", ltr=True)
        y += 6
    for line in _wrap(pdf, data["address"], INNER, 11):
        _write(pdf, SIDE, y, INNER, 6, line, 11, GRAY, align="C")
        y += 6
    y += 4

    details = [("رقم الطلب", data["order_no"], True), ("تاريخ الاستلام", data["date"], True)]
    if data["due"]:
        details.append(("موعد التسليم", data["due"], True))
    names = _wrap(pdf, data["customer"], INNER - 60, 13, True)
    height = max(len(names) * 7 + 9, len(details) * 6.5) + 6
    pdf.set_fill_color(*PALE)
    pdf.rect(SIDE, y, INNER, height, style="F", round_corners=True, corner_radius=3)
    _write(pdf, right - 64, y + 3, 60, 6, "فاتورة إلى", 10, GRAY)
    for number, line in enumerate(names):
        _write(pdf, right - INNER + 56, y + 9 + number * 7, INNER - 60, 7, line, 13, bold=True)
    for number, (label, value, ltr) in enumerate(details):
        _write(pdf, SIDE + 30, y + 3 + number * 6.5, 24, 6.5, label, 10, GRAY)
        _write(pdf, SIDE + 3, y + 3 + number * 6.5, 28, 6.5, value, 10.5, bold=True, align="L", ltr=ltr)
    y += height + 5

    def cells(values, top, h, size, color=NAVY, bold=False):
        x = right
        for width, value, align in zip(COLUMNS, values, ("R", "C", "C", "L")):
            x -= width
            if value:
                _write(pdf, x + 2, top, width - 4, h, value, size, color, bold, align)

    pdf.set_fill_color(*NAVY)
    pdf.rect(SIDE, y, INNER, 9, style="F", round_corners=True, corner_radius=2)
    cells(("القطعة", "الكمية", "السعر", "المجموع"), y, 9, 11, (255, 255, 255), True)
    y += 9
    for item in data["items"]:
        lines = _wrap(pdf, item["name"], COLUMNS[0] - 4, 11.5)
        notes = _wrap(pdf, f"ملاحظة: {item['note']}", COLUMNS[0] - 4, 9.5) if item["note"] else []
        row = max(1, len(lines)) * 6 + len(notes) * 5 + 4
        for number, line in enumerate(lines):
            _write(pdf, right - COLUMNS[0] + 2, y + 2 + number * 6, COLUMNS[0] - 4, 6, line, 11.5)
        for number, line in enumerate(notes):
            _write(pdf, right - COLUMNS[0] + 2, y + 2 + len(lines) * 6 + number * 5, COLUMNS[0] - 4, 5, line, 9.5, BLUE)
        cells(("", item["quantity"], item["price"], item["total"]), y + 2, 6, 11.5)
        y += row
        pdf.set_draw_color(*LINE)
        pdf.line(SIDE, y, right, y)
    y += 4

    for label, value, strong in data["totals"]:
        h = 10 if strong else 7
        if strong:
            pdf.set_fill_color(*PALE)
            pdf.rect(SIDE, y, INNER, h, style="F", round_corners=True, corner_radius=2)
        _write(pdf, right - 64, y, 61, h, label, 14 if strong else 11.5, bold=strong)
        _write(pdf, SIDE + 3, y, 60, h, f"{value} {data['currency']}", 14 if strong else 11.5, bold=strong, align="L")
        y += h + 1
    if data["note"]:
        y += 4
        for line in _wrap(pdf, data["note"], INNER, 10.5):
            _write(pdf, SIDE, y, INNER, 6, line, 10.5, GRAY, align="C")
            y += 6
    return _barcode(pdf, y + 6, data["order_no"]) + SIDE


def _page(height):
    pdf = new_pdf(format=(WIDTH, height))
    pdf.add_font("Text", fname=str(FONTS / "Tajawal-Medium.ttf"))
    pdf.add_page()
    return pdf


def invoice_pdf(data):
    height = _draw(_page(2000), data)  # once to measure, once for real
    pdf = _page(max(height, WIDTH))
    pdf.set_title(data["order_no"])
    _draw(pdf, data)
    return bytes(pdf.output())
