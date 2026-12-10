"""The full conversion pipeline: picture -> cross-stitch pattern (no Telegram here)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .cleanup import background_mask, merge_rare, remove_noise
from .color import rgb_to_lab
from .dither import dither as error_diffusion
from .image_io import load_image
from .palette import Palette, brand_name, get_palette
from .params import Params
from .quantize import quantize, quantize_flat
from .resize import preprocess, resize_to_grid
from .stats import size_cm, skeins
from .symbols import assign_symbols


@dataclass(frozen=True)
class PatternColor:
    code: str
    name_en: str
    name_ru: str | None
    hex: str
    rgb: tuple[int, int, int]
    symbol: str
    count: int
    skeins: float
    dmc: str | None = None  # closest DMC number for non-DMC threads

    def name(self, lang: str = "en") -> str:
        return self.name_ru if lang == "ru" and self.name_ru else self.name_en

    def label(self, lang: str = "en") -> str:
        """Name for legends; Gamma threads also show their closest DMC number."""
        name = self.name(lang)
        if self.dmc and f"DMC {self.dmc}" not in name:
            name += f" (≈ DMC {self.dmc})"
        return name


@dataclass
class Pattern:
    """A finished pattern.

    ``grid[y, x]`` is an index into ``colors`` or -1 for an empty cell.
    ``colors`` is sorted by stitch count, descending (symbols follow this order).
    """

    grid: np.ndarray
    colors: list[PatternColor]
    params: Params
    meta: dict = field(default_factory=dict)

    @property
    def width(self) -> int:
        return int(self.grid.shape[1])

    @property
    def height(self) -> int:
        return int(self.grid.shape[0])

    @property
    def brand(self) -> str:
        """Thread brand of the pattern colours ("DMC", "Gamma")."""
        return brand_name(self.params.palette)

    @property
    def total_stitches(self) -> int:
        return int((self.grid >= 0).sum())

    @property
    def size_cm(self) -> tuple[float, float]:
        fc = self.params.fabric_count
        return size_cm(self.width, fc), size_cm(self.height, fc)

    def legend(self, sort: str | None = None) -> list[PatternColor]:
        """Colours in legend order: by count (default) or by thread number."""
        sort = sort or self.params.legend_sort
        if sort == "code":
            return sorted(self.colors, key=_code_key)
        return list(self.colors)

    def rgb_image(self, empty: tuple[int, int, int] = (255, 255, 255)) -> np.ndarray:
        lut = np.array([c.rgb for c in self.colors] + [empty], dtype=np.uint8)
        return lut[self.grid]  # -1 picks the last row = empty colour


def _code_key(c: PatternColor) -> tuple[int, int, str]:
    return (0, int(c.code), "") if c.code.isdigit() else (1, 0, c.code)


def convert_array(
    rgb: np.ndarray, alpha: np.ndarray, params: Params, palette: Palette | None = None
) -> Pattern:
    """Convert an already-loaded image (RGB uint8 + opaque mask)."""
    p = params.validated()
    pal = palette or get_palette(p.palette)

    # 1-4: pre-processing and resize to the stitch grid.
    rgb, alpha = preprocess(rgb, alpha, p)
    small, mask = resize_to_grid(rgb, alpha, p)
    h, w = mask.shape

    # 5: Lab.
    lab = rgb_to_lab(small)

    # Background removal: becomes empty cells, so it does not use palette slots.
    if p.remove_bg:
        mask = mask & ~background_mask(lab, mask)

    grid = np.full((h, w), -1, dtype=np.int32)  # palette indices for now
    if mask.any():
        # 6-7: pick thread colours from the chosen palette.
        if p.mode == "drawing" and p.max_colors:
            ref = rgb[alpha]
            ref = ref[:: max(1, len(ref) // 250_000)]  # subsample big pictures
            idx = quantize_flat(lab[mask], small[mask], ref, pal.lab, p.max_colors, seed=p.seed)
        else:
            idx = quantize(lab[mask], small[mask], pal.lab, p.max_colors, seed=p.seed)
        grid[mask] = idx
        # 8: dithering over the threads chosen above.
        if p.dither != "none":
            used = np.unique(idx)
            local = error_diffusion(lab, mask, pal.lab[used], p.dither)
            grid = np.where(local >= 0, used[np.maximum(local, 0)], -1)
        # 9: cleanup. Dithered patterns are noisy by design: keep isolated cells.
        level = p.denoise if p.dither == "none" else 0
        if p.mode == "pixel":
            level = 0  # every art pixel is intentional
        grid = remove_noise(grid, level)
        grid = merge_rare(grid, pal.lab, p.min_color_stitches)

    return _finish(grid, pal, p)


def _finish(grid_pal: np.ndarray, pal: Palette, p: Params) -> Pattern:
    """10-11: statistics, sort colours by usage, assign symbols, re-index grid."""
    used, counts = np.unique(grid_pal[grid_pal >= 0], return_counts=True)
    order = np.lexsort((used, -counts))  # by count desc, then palette order
    used, counts = used[order], counts[order]
    symbols = assign_symbols(len(used))
    colors = []
    for pi, cnt, sym in zip(used.tolist(), counts.tolist(), symbols, strict=True):
        t = pal.threads[pi]
        colors.append(
            PatternColor(
                code=t.code,
                name_en=t.name_en,
                name_ru=t.name_ru,
                hex=t.hex,
                rgb=t.rgb,
                symbol=sym,
                count=int(cnt),
                skeins=round(skeins(int(cnt), p.fabric_count, p.strands), 2),
                dmc=t.dmc,
            )
        )
    remap = np.full(len(pal) + 1, -1, dtype=np.int32)
    remap[used] = np.arange(len(used))
    grid = remap[grid_pal]  # -1 indexes the last element, which is -1
    return Pattern(
        grid=grid.astype(np.int16),
        colors=colors,
        params=p,
        meta={"skeins_total": sum(math.ceil(c.skeins) for c in colors)},
    )


def convert(source: str | Path | bytes, params: Params | None = None) -> Pattern:
    """Load a picture (path or bytes) and convert it with ``params``."""
    rgb, alpha = load_image(source)
    return convert_array(rgb, alpha, params or Params())
