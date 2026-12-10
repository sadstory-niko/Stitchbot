"""Printable PDF chart: overview page, chart pages with overlap, legend pages."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Literal

from PIL import Image
from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from converter.pipeline import Pattern
from locales import t

from .render import FONT_BOLD_PATH, FONT_PATH, ink_for

RenderMode = Literal["color_symbols", "color", "bw_symbols"]
TELEGRAM_UPLOAD_LIMIT = 50 * 1024 * 1024

_FONT, _FONT_B = "DejaVuSans", "DejaVuSans-Bold"
_registered = False


def _register_fonts() -> None:
    global _registered
    if not _registered:  # fonts are embedded (subset) into every PDF
        pdfmetrics.registerFont(TTFont(_FONT, str(FONT_PATH)))
        pdfmetrics.registerFont(TTFont(_FONT_B, str(FONT_BOLD_PATH)))
        _registered = True


@dataclass(frozen=True)
class PdfOptions:
    paper: Literal["A4", "Letter"] = "A4"
    mode: RenderMode = "color_symbols"
    cols: int = 60  # cells per page in portrait (swapped for landscape)
    rows: int = 80
    overlap: int = 2
    lang: str = "ru"
    title: str | None = None


@dataclass(frozen=True)
class PageTile:
    number: int  # 1-based chart page number
    x0: int
    y0: int
    x1: int  # exclusive
    y1: int


def _rgb(c: tuple[int, int, int]) -> Color:
    return Color(c[0] / 255, c[1] / 255, c[2] / 255)


def _starts(total: int, per_page: int, overlap: int) -> list[int]:
    if total <= per_page:
        return [0]
    step = per_page - overlap
    starts = list(range(0, total - overlap, step))
    return [s for s in starts if s < total]


def plan_pages(w: int, h: int, opts: PdfOptions) -> tuple[bool, list[PageTile]]:
    """Choose orientation and split the chart into page tiles.

    Wide charts get landscape pages (cols and rows swapped). Returns
    ``(landscape?, tiles)`` with tiles ordered row by row.
    """
    land = w > h
    cols, rows = (opts.rows, opts.cols) if land else (opts.cols, opts.rows)
    tiles = []
    n = 1
    for y0 in _starts(h, rows, opts.overlap):
        for x0 in _starts(w, cols, opts.overlap):
            tiles.append(PageTile(n, x0, y0, min(x0 + cols, w), min(y0 + rows, h)))
            n += 1
    return land, tiles


def build_pdf(p: Pattern, opts: PdfOptions | None = None) -> bytes:
    opts = opts or PdfOptions()
    _register_fonts()
    land, tiles = plan_pages(p.width, p.height, opts)
    base = A4 if opts.paper == "A4" else LETTER
    size = landscape(base) if land else portrait(base)
    buf = io.BytesIO()
    cv = Canvas(buf, pagesize=size, pageCompression=1)
    cv.setTitle(opts.title or t(opts.lang, "pdf_title"))
    cv.setCreator("stitchbot")
    total_pages = 1 + len(tiles) + _legend_page_count(p, size)
    _overview_page(cv, p, tiles, size, opts, total_pages)
    for tile in tiles:
        cv.showPage()
        _chart_page(cv, p, tile, tiles, size, opts, total_pages)
    _legend_pages(cv, p, size, opts, 1 + len(tiles), total_pages)
    cv.save()
    return buf.getvalue()


def split_for_upload(data: bytes, limit: int = TELEGRAM_UPLOAD_LIMIT) -> list[bytes]:
    """Split a PDF into several files below ``limit`` (rarely needed: vector
    charts are small). Pages are kept whole and in order."""
    if len(data) <= limit:
        return [data]
    from pypdf import PdfReader, PdfWriter  # optional dependency, only for huge charts

    reader = PdfReader(io.BytesIO(data))
    parts = math.ceil(len(data) / (limit * 0.9))
    per = math.ceil(len(reader.pages) / parts)
    out = []
    for i in range(0, len(reader.pages), per):
        wr = PdfWriter()
        for page in reader.pages[i : i + per]:
            wr.add_page(page)
        b = io.BytesIO()
        wr.write(b)
        out.append(b.getvalue())
    return out


# ---------------------------------------------------------------- pages


def _footer(cv: Canvas, size: tuple[float, float], lang: str, n: int, total: int) -> None:
    cv.setFont(_FONT, 7)
    cv.setFillColorRGB(0.4, 0.4, 0.4)
    cv.drawCentredString(size[0] / 2, 14, t(lang, "pdf_page", n=n, total=total))
    cv.setFillColorRGB(0, 0, 0)


def _overview_page(cv, p, tiles, size, opts, total_pages) -> None:
    lang = opts.lang
    W, H = size
    m = 36
    cv.setFont(_FONT_B, 18)
    cv.drawString(m, H - m - 10, opts.title or t(lang, "pdf_title"))
    wcm, hcm = p.size_cm
    lines = [
        t(lang, "pdf_size_cells", w=p.width, h=p.height),
        t(lang, "pdf_size_cm", w=wcm, h=hcm, ct=p.params.fabric_count),
        t(lang, "pdf_colors", brand=p.brand, n=len(p.colors), stitches=p.total_stitches),
        t(lang, "pdf_strands", n=p.params.strands),
        t(lang, "pdf_pages", n=len(tiles), overlap=opts.overlap),
    ]
    cv.setFont(_FONT, 10)
    y = H - m - 34
    for line in lines:
        cv.drawString(m, y, line)
        y -= 14

    # Picture of the whole chart with the page split drawn on top.
    box_w, box_h = W - 2 * m, y - m - 20
    scale = min(box_w / p.width, box_h / p.height)
    iw, ih = p.width * scale, p.height * scale
    ox, oy = m + (box_w - iw) / 2, m + 20 + (box_h - ih) / 2
    img = Image.fromarray(p.rgb_image()).resize(
        (max(1, int(p.width * 4)), max(1, int(p.height * 4))), Image.Resampling.NEAREST
    )
    cv.drawImage(ImageReader(img), ox, oy, iw, ih)
    cv.setStrokeColorRGB(0.1, 0.3, 0.9)
    cv.setLineWidth(0.8)
    cv.setFont(_FONT_B, max(6, min(14, scale * 10)))
    for tile in tiles:
        x = ox + tile.x0 * scale
        yy = oy + (p.height - tile.y1) * scale
        tw, th = (tile.x1 - tile.x0) * scale, (tile.y1 - tile.y0) * scale
        cv.rect(x, yy, tw, th, stroke=1, fill=0)
        cv.setFillColorRGB(0.1, 0.3, 0.9)
        cv.drawCentredString(x + tw / 2, yy + th / 2, str(tile.number + 1))
    cv.setFillColorRGB(0, 0, 0)
    cv.setStrokeColorRGB(0, 0, 0)
    _footer(cv, size, lang, 1, total_pages)


def _chart_page(cv, p, tile: PageTile, tiles, size, opts: PdfOptions, total_pages) -> None:
    lang = opts.lang
    W, H = size
    margin, ruler, header = 28, 16, 30
    cols, rows = tile.x1 - tile.x0, tile.y1 - tile.y0
    land = W > H
    max_cols, max_rows = (opts.rows, opts.cols) if land else (opts.cols, opts.rows)
    avail_w = W - 2 * margin - 2 * ruler
    avail_h = H - 2 * margin - 2 * ruler - header
    cell = min(avail_w / max_cols, avail_h / max_rows)
    gx = margin + ruler
    top = H - margin - header - ruler
    gy = top - rows * cell  # bottom of the grid

    def cx(x: int) -> float:
        return gx + (x - tile.x0) * cell

    def cy(y: int) -> float:  # top edge of row y
        return top - (y - tile.y0) * cell

    # Header: page number, cell range and a mini-map of the page position.
    cv.setFont(_FONT_B, 11)
    cv.drawString(margin, H - margin - 8, t(lang, "pdf_chart_page", n=tile.number + 1))
    cv.setFont(_FONT, 8)
    cv.drawString(
        margin,
        H - margin - 21,
        t(lang, "pdf_range", x0=tile.x0 + 1, x1=tile.x1, y0=tile.y0 + 1, y1=tile.y1),
    )
    _minimap(cv, p, tile, tiles, W - margin - 60, H - margin - 26, 60, 24)

    color_cells = opts.mode in ("color_symbols", "color")
    sym = opts.mode in ("color_symbols", "bw_symbols")
    grid = p.grid
    if color_cells:  # fill cells, merging horizontal runs of the same colour
        for y in range(tile.y0, tile.y1):
            row = grid[y]
            x = tile.x0
            while x < tile.x1:
                v = int(row[x])
                x2 = x + 1
                while x2 < tile.x1 and row[x2] == v:
                    x2 += 1
                if v >= 0:
                    cv.setFillColor(_rgb(p.colors[v].rgb))
                    cv.rect(cx(x), cy(y) - cell, (x2 - x) * cell, cell, stroke=0, fill=1)
                x = x2
    if sym:
        fs1, fs2 = cell * 0.72, cell * 0.5
        for y in range(tile.y0, tile.y1):
            for x in range(tile.x0, tile.x1):
                v = int(grid[y, x])
                if v < 0:
                    continue
                col = p.colors[v]
                ink = ink_for(col.rgb) if color_cells else (0, 0, 0)
                cv.setFillColorRGB(ink[0] / 255, ink[1] / 255, ink[2] / 255)
                fs = fs1 if len(col.symbol) == 1 else fs2
                cv.setFont(_FONT, fs)
                cv.drawCentredString(cx(x) + cell / 2, cy(y) - cell / 2 - fs * 0.35, col.symbol)
    cv.setFillColorRGB(0, 0, 0)

    # Grid lines: thin everywhere, bold every 10 cells of the whole chart.
    for x in range(tile.x0, tile.x1 + 1):
        bold = x % 10 == 0
        cv.setLineWidth(1.0 if bold else 0.25)
        cv.setStrokeColorRGB(*((0, 0, 0) if bold else (0.6, 0.6, 0.6)))
        cv.line(cx(x), gy, cx(x), top)
    for y in range(tile.y0, tile.y1 + 1):
        bold = y % 10 == 0
        cv.setLineWidth(1.0 if bold else 0.25)
        cv.setStrokeColorRGB(*((0, 0, 0) if bold else (0.6, 0.6, 0.6)))
        cv.line(gx, cy(y), gx + cols * cell, cy(y))
    cv.setLineWidth(0.8)
    cv.setStrokeColorRGB(0, 0, 0)
    cv.rect(gx, gy, cols * cell, rows * cell, stroke=1, fill=0)

    # Rulers with global cell numbers.
    cv.setFont(_FONT, 6.5)
    for x in range(tile.x0, tile.x1 + 1):
        if x % 10 == 0 and x > 0:
            cv.drawCentredString(cx(x), top + 4, str(x))
            cv.drawCentredString(cx(x), gy - 9, str(x))
    for y in range(tile.y0, tile.y1 + 1):
        if y % 10 == 0 and y > 0:
            cv.drawRightString(gx - 3, cy(y) - 2, str(y))
            cv.drawString(gx + cols * cell + 3, cy(y) - 2, str(y))

    # Centre marks (red triangles) where the chart centre falls on this page.
    cv.setFillColorRGB(0.85, 0, 0)
    mx, my = p.width / 2, p.height / 2
    s = 5
    if tile.x0 <= mx <= tile.x1:
        xx = gx + (mx - tile.x0) * cell
        _triangle(cv, [(xx - s, top + 14), (xx + s, top + 14), (xx, top + 14 - s * 1.4)])
    if tile.y0 <= my <= tile.y1:
        yy = top - (my - tile.y0) * cell
        _triangle(cv, [(gx - 16, yy - s), (gx - 16, yy + s), (gx - 16 + s * 1.4, yy)])

    # Overlap/joining marks: dashed blue line where the next page starts.
    cv.setStrokeColorRGB(0.1, 0.3, 0.9)
    cv.setFillColorRGB(0.1, 0.3, 0.9)
    cv.setLineWidth(1.2)
    cv.setDash(3, 2)
    for other in tiles:
        if other.y0 == tile.y0 and tile.x0 < other.x0 < tile.x1:
            cv.line(cx(other.x0), gy - 2, cx(other.x0), top + 2)
            cv.setFont(_FONT, 6)
            cv.drawString(cx(other.x0) + 2, gy - 18, f"→ {other.number + 1}")
        if other.x0 == tile.x0 and tile.y0 < other.y0 < tile.y1:
            cv.line(gx - 2, cy(other.y0), gx + cols * cell + 2, cy(other.y0))
            cv.setFont(_FONT, 6)
            cv.drawString(gx + cols * cell + 14, cy(other.y0) - 2, f"↓ {other.number + 1}")
    cv.setDash()
    cv.setFillColorRGB(0, 0, 0)
    cv.setStrokeColorRGB(0, 0, 0)
    _footer(cv, size, lang, tile.number + 1, total_pages)


def _triangle(cv: Canvas, pts: list[tuple[float, float]]) -> None:
    path = cv.beginPath()
    path.moveTo(*pts[0])
    for pt in pts[1:]:
        path.lineTo(*pt)
    path.close()
    cv.drawPath(path, stroke=0, fill=1)


def _minimap(cv, p, tile, tiles, x, y, w, h) -> None:
    s = min(w / p.width, h / p.height)
    cv.setLineWidth(0.4)
    cv.setStrokeColorRGB(0.5, 0.5, 0.5)
    for o in tiles:
        cv.rect(x + o.x0 * s, y + (p.height - o.y1) * s, (o.x1 - o.x0) * s, (o.y1 - o.y0) * s)
    cv.setFillColorRGB(0.1, 0.3, 0.9)
    cv.rect(
        x + tile.x0 * s,
        y + (p.height - tile.y1) * s,
        (tile.x1 - tile.x0) * s,
        (tile.y1 - tile.y0) * s,
        stroke=0,
        fill=1,
    )
    cv.setFillColorRGB(0, 0, 0)
    cv.setStrokeColorRGB(0, 0, 0)


_ROW_H = 16
_LEGEND_TOP = 70


def _rows_per_page(size: tuple[float, float]) -> int:
    return int((size[1] - _LEGEND_TOP - 50) // _ROW_H)


def _legend_page_count(p: Pattern, size) -> int:
    return max(1, math.ceil(len(p.colors) / _rows_per_page(size)))


def _legend_pages(cv, p: Pattern, size, opts: PdfOptions, first_page: int, total) -> None:
    lang = opts.lang
    W, H = size
    m = 36
    per = _rows_per_page(size)
    colors = p.legend()
    cols_x = [m, m + 34, m + 66, m + 120, W - m - 150, W - m - 70]
    heads = [
        "",
        t(lang, "pdf_symbol"),
        p.brand,
        t(lang, "pdf_name"),
        t(lang, "pdf_stitches"),
        t(lang, "pdf_skeins"),
    ]
    for page_i in range(_legend_page_count(p, size)):
        cv.showPage()
        cv.setFont(_FONT_B, 14)
        cv.drawString(m, H - m - 6, t(lang, "pdf_legend"))
        cv.setFont(_FONT, 8)
        cv.drawString(
            m,
            H - m - 20,
            t(
                lang,
                "pdf_legend_note",
                brand=p.brand,
                ct=p.params.fabric_count,
                n=p.params.strands,
            ),
        )
        y = H - _LEGEND_TOP
        cv.setFont(_FONT_B, 8)
        for hx, text in zip(cols_x, heads, strict=True):
            cv.drawString(hx, y, text)
        y -= _ROW_H
        chunk = colors[page_i * per : (page_i + 1) * per]
        for col in chunk:
            cv.setFillColor(_rgb(col.rgb))
            cv.setStrokeColorRGB(0.3, 0.3, 0.3)
            cv.setLineWidth(0.4)
            cv.rect(cols_x[0], y - 3, 26, 12, stroke=1, fill=1)
            # symbol exactly as on the chart
            bg = col.rgb if opts.mode != "bw_symbols" else (255, 255, 255)
            cv.setFillColor(_rgb(bg))
            cv.rect(cols_x[1], y - 3, 12, 12, stroke=1, fill=1)
            ink = ink_for(bg)
            cv.setFillColorRGB(ink[0] / 255, ink[1] / 255, ink[2] / 255)
            cv.setFont(_FONT, 9 if len(col.symbol) == 1 else 6)
            cv.drawCentredString(cols_x[1] + 6, y, col.symbol)
            cv.setFillColorRGB(0, 0, 0)
            cv.setFont(_FONT, 9)
            cv.drawString(cols_x[2], y, col.code)
            cv.drawString(cols_x[3], y, col.label(lang)[:48])
            cv.drawRightString(cols_x[4] + 50, y, str(col.count))
            cv.drawRightString(cols_x[5] + 50, y, f"{col.skeins:.2f} ({math.ceil(col.skeins)})")
            y -= _ROW_H
        if page_i == _legend_page_count(p, size) - 1:
            y -= 6
            cv.setFont(_FONT_B, 9)
            cv.drawString(
                m,
                y,
                t(
                    lang,
                    "pdf_totals",
                    n=len(colors),
                    stitches=p.total_stitches,
                    skeins=p.meta.get("skeins_total", 0),
                ),
            )
        _footer(cv, size, lang, first_page + page_i + 1, total)
