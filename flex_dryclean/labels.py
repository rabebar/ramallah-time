"""Small name stickers, one for each piece, as a PDF in real millimetres.

A PDF and not a web page: phones ignore page sizes set by a page, and a sticker that moves two millimetres is useless.
Two ways to print: ready-cut A4 sticker sheets on any printer, or a small printer with a roll of stickers.
"""
import logging
from pathlib import Path

logging.getLogger("fontTools").setLevel(logging.WARNING)

FONT = Path(__file__).with_name("fonts") / "Tajawal-Bold.ttf"
# A4 sheets sold ready-cut: columns, rows, sticker width and height, left and top margin, gap between columns (mm)
SHEETS = {
    "64": {"cols": 4, "rows": 16, "w": 48.5, "h": 16.9, "left": 8.0, "top": 13.3, "gap": 0.0},
    "56": {"cols": 4, "rows": 14, "w": 52.5, "h": 21.2, "left": 0.0, "top": 0.1, "gap": 0.0},
    "65": {"cols": 5, "rows": 13, "w": 38.1, "h": 21.2, "left": 4.75, "top": 10.7, "gap": 2.5},
}
ROLL_WIDTH, ROLL_HEIGHT = (20, 100), (10, 60)  # accepted sizes in mm
MAX_LABELS = 300
PT = 25.4 / 72


def per_sheet(sheet):
    return SHEETS[sheet]["cols"] * SHEETS[sheet]["rows"]


def _splits(words):
    """Every way to put the words on one, two or three lines."""
    n = len(words)
    yield [" ".join(words)]
    for i in range(1, n):
        yield [" ".join(words[:i]), " ".join(words[i:])]
    for i in range(1, n - 1):
        for j in range(i + 1, n):
            yield [" ".join(words[:i]), " ".join(words[i:j]), " ".join(words[j:])]


def fit(pdf, name, width, height):
    """(lines, size in points): the split that lets the name be largest."""
    words = name.split()[:8] or [" "]
    pdf.set_font("Name", size=100)
    best = None
    for lines in _splits(words):
        widest = max(pdf.get_string_width(line) for line in lines) or 1
        size = min(100 * width / widest, height / (len(lines) * 1.12 * PT), 24)
        # biggest name first; between equals, the most even lines
        if best is None or size > best[1] + 0.2 or (size > best[1] - 0.2 and widest < best[2]):
            best = (lines, size, widest)
    return best[:2]


def new_pdf(**options):
    from fpdf import FPDF
    pdf = FPDF(unit="mm", **options)
    pdf.set_auto_page_break(False)
    pdf.set_margin(0)
    pdf.c_margin = 0
    pdf.set_title("FLEX")
    pdf.add_font("Name", fname=str(FONT))
    pdf.set_text_shaping(True)
    return pdf


def label_size(kind, sheet, width, height):
    return (width, height) if kind == "roll" else (SHEETS[sheet]["w"], SHEETS[sheet]["h"])


def fit_label(pdf, name, w, h):
    # Printers cut and feed up to a millimetre off, so the name keeps clear of the edge.
    return fit(pdf, name, w - 5, h - 3.5)


def preview(name, kind, sheet="64", width=50, height=20):
    """What one sticker will look like: sizes in mm, for the page to draw."""
    w, h = label_size(kind, sheet, width, height)
    lines, size = fit_label(new_pdf(), name, w, h)
    return {"width": w, "height": h, "lines": lines, "font": round(size * PT, 3)}


def labels_pdf(name, count, kind, sheet="64", width=50, height=20, start=1):
    count = max(1, min(int(count), MAX_LABELS))
    roll = kind == "roll"
    pdf = new_pdf(orientation="L" if roll and width > height else "P", format=(min(width, height), max(width, height)) if roll else "A4")
    w, h = label_size(kind, sheet, width, height)
    pdf.add_page()
    lines, size = fit_label(pdf, name, w, h)
    line_height = size * 1.12 * PT
    slot = 0 if roll else (max(1, min(int(start), per_sheet(sheet))) - 1)
    for index in range(count):
        if roll:
            x = y = 0
            if index:
                pdf.add_page()
        else:
            s = SHEETS[sheet]
            position = (slot + index) % per_sheet(sheet)
            if index and position == 0:
                pdf.add_page()
            # from the right, the way the sheet is read and counted on screen
            x = s["left"] + (s["cols"] - 1 - position % s["cols"]) * (s["w"] + s["gap"])
            y = s["top"] + (position // s["cols"]) * s["h"]
        pdf.set_font("Name", size=size)
        top = y + (h - line_height * len(lines)) / 2
        for number, line in enumerate(lines):
            pdf.set_xy(x, top + number * line_height)
            pdf.cell(w, line_height, line, align="C")
    return bytes(pdf.output())
