"""Raster renders: the gridded PNG chart and the "how it will look" stitched preview."""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from converter.pipeline import Pattern

FONT_DIR = Path(__file__).resolve().parent.parent / "data" / "fonts"
FONT_PATH = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD_PATH = FONT_DIR / "DejaVuSans-Bold.ttf"

GRID_THIN = (170, 170, 170)
GRID_BOLD = (40, 40, 40)
EMPTY = (255, 255, 255)
FABRIC = (236, 230, 216)


@lru_cache(maxsize=32)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_BOLD_PATH if bold else FONT_PATH), size)


def ink_for(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Black or white symbol, whichever contrasts more with the cell colour."""
    r, g, b = rgb
    return (0, 0, 0) if 0.299 * r + 0.587 * g + 0.114 * b > 140 else (255, 255, 255)


def chart_cell_px(w: int, h: int) -> int:
    return max(8, min(24, 4000 // max(w, h)))


def _symbol_tiles(p: Pattern, c: int, with_color: bool = True) -> np.ndarray:
    """(n+1, c, c, 3) tiles: one per colour plus an empty tile at the end."""
    tiles = np.empty((len(p.colors) + 1, c, c, 3), dtype=np.uint8)
    for i, col in enumerate(p.colors):
        bg = col.rgb if with_color else EMPTY
        tile = Image.new("RGB", (c, c), bg)
        d = ImageDraw.Draw(tile)
        size = int(c * (0.8 if len(col.symbol) == 1 else 0.55))
        d.text((c / 2, c / 2), col.symbol, fill=ink_for(bg), font=font(size), anchor="mm")
        tiles[i] = np.asarray(tile)
    tiles[-1] = EMPTY
    return tiles


def _draw_grid(img: np.ndarray, w: int, h: int, c: int) -> None:
    """Thin line between all cells, bold line every 10 cells (in place)."""
    for x in range(w + 1):
        col = min(x * c, img.shape[1] - 1)
        img[:, col] = GRID_BOLD if x % 10 == 0 or x == w else GRID_THIN
    for y in range(h + 1):
        row = min(y * c, img.shape[0] - 1)
        img[row, :] = GRID_BOLD if y % 10 == 0 or y == h else GRID_THIN
    for x in range(0, w + 1, 10):  # make the bold lines 2 px wide
        img[:, max(0, min(x * c, img.shape[1] - 1) - 1)] = GRID_BOLD
    for y in range(0, h + 1, 10):
        img[max(0, min(y * c, img.shape[0] - 1) - 1), :] = GRID_BOLD


def render_chart(p: Pattern, symbols: bool = True) -> Image.Image:
    """Colour chart with symbols, grid, bold lines every 10 and numbered edges."""
    w, h = p.width, p.height
    c = chart_cell_px(w, h)
    if symbols:
        tiles = _symbol_tiles(p, c)
        body = tiles[p.grid].transpose(0, 2, 1, 3, 4).reshape(h * c, w * c, 3).copy()
    else:
        body = np.repeat(np.repeat(p.rgb_image(EMPTY), c, 0), c, 1)
    body = np.concatenate([body, np.zeros((1, w * c, 3), np.uint8)], 0)
    body = np.concatenate([body, np.zeros((h * c + 1, 1, 3), np.uint8)], 1)
    _draw_grid(body, w, h, c)

    fs = max(10, min(16, int(c * 0.9)))
    m = fs * 3  # margin for numbers
    canvas = Image.new("RGB", (w * c + 1 + 2 * m, h * c + 1 + 2 * m), "white")
    canvas.paste(Image.fromarray(body), (m, m))
    d = ImageDraw.Draw(canvas)
    f = font(fs)
    for x in range(10, w + 1, 10):
        px = m + x * c
        d.text((px, m - 4), str(x), fill="black", font=f, anchor="md")
        d.text((px, m + h * c + 6), str(x), fill="black", font=f, anchor="ma")
    for y in range(10, h + 1, 10):
        py = m + y * c
        d.text((m - 6, py), str(y), fill="black", font=f, anchor="rm")
        d.text((m + w * c + 6, py), str(y), fill="black", font=f, anchor="lm")
    # Centre marks: small triangles pointing at the middle row and column.
    cx, cy = m + (w * c) / 2, m + (h * c) / 2
    t = fs * 0.6
    d.polygon([(cx - t, 2), (cx + t, 2), (cx, 2 + t * 1.4)], fill=(200, 0, 0))
    d.polygon([(2, cy - t), (2, cy + t), (2 + t * 1.4, cy)], fill=(200, 0, 0))
    return canvas


def render_stitched(p: Pattern, max_px: int = 1600) -> Image.Image:
    """Approximate look of the finished embroidery (crosses on fabric)."""
    w, h = p.width, p.height
    c = max(2, min(16, max_px // max(w, h)))
    if c < 6:  # too small to draw crosses: just colour blocks on fabric
        return Image.fromarray(np.repeat(np.repeat(p.rgb_image(FABRIC), c, 0), c, 1))
    tiles = np.empty((len(p.colors) + 1, c, c, 3), dtype=np.uint8)
    lw = max(2, c // 3)
    for i, col in enumerate(p.colors + [None]):  # type: ignore[operator]
        tile = Image.new("RGB", (c, c), FABRIC)
        if col is not None:
            d = ImageDraw.Draw(tile)
            dark = tuple(int(v * 0.75) for v in col.rgb)
            d.line([(0, c - 1), (c - 1, 0)], fill=dark, width=lw)  # bottom stitch
            d.line([(0, 0), (c - 1, c - 1)], fill=col.rgb, width=lw)  # top stitch
        tiles[i] = np.asarray(tile)
    body = tiles[p.grid].transpose(0, 2, 1, 3, 4).reshape(h * c, w * c, 3)
    return Image.fromarray(np.ascontiguousarray(body))


def to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def to_jpeg_bytes(img: Image.Image, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def swatch(rgb: tuple[int, int, int], size: int = 256) -> bytes:
    """A plain colour sample (for /palette lookups)."""
    return to_png_bytes(Image.new("RGB", (size, size), rgb))
