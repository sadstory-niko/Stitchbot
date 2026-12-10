"""Conversion parameters with validation and defaults (see section 4 of the spec)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from typing import Any, Literal

Dither = Literal["none", "fs", "atkinson"]
Mode = Literal["photo", "drawing", "pixel"]
PaletteId = Literal["dmc", "gamma"]
PALETTE_IDS = ("dmc", "gamma")

MIN_WIDTH, MAX_WIDTH = 10, 400
MIN_COLORS, MAX_COLORS = 2, 120
FABRIC_COUNTS = (11, 14, 16, 18, 20, 22, 25, 28)


@dataclass(frozen=True)
class Params:
    width: int = 100
    height: int | None = None  # None = keep aspect ratio
    max_colors: int | None = 32  # None = no limit
    dither: Dither = "none"
    mode: Mode = "photo"
    remove_bg: bool = False
    denoise: int = 1  # 0 = off, 1..3 = stronger
    min_color_stitches: int = 0  # merge colours used less often than this
    brightness: float = 1.0
    contrast: float = 1.0
    saturation: float = 1.0
    fabric_count: int = 14
    strands: int = 2
    rotate: int = 0  # 0 / 90 / 180 / 270 (clockwise)
    crop: Literal["none", "square"] = "none"
    legend_sort: Literal["count", "code"] = "count"
    max_side: int = MAX_WIDTH  # hard cap on width and height in cells
    seed: int = 0  # k-means seed: same params -> same pattern
    palette: PaletteId = "dmc"  # thread brand: "dmc" or "gamma"

    def validated(self) -> Params:
        """Clamp/normalise values; raise ValueError for unknown enum values."""
        if self.dither not in ("none", "fs", "atkinson"):
            raise ValueError(f"dither: {self.dither}")
        if self.mode not in ("photo", "drawing", "pixel"):
            raise ValueError(f"mode: {self.mode}")
        if self.rotate % 90:
            raise ValueError(f"rotate: {self.rotate}")
        cap = max(MIN_WIDTH, min(self.max_side, MAX_WIDTH))
        colors = self.max_colors
        if colors is not None:
            colors = max(MIN_COLORS, min(int(colors), MAX_COLORS))
        return replace(
            self,
            width=max(MIN_WIDTH, min(int(self.width), cap)),
            height=None if self.height is None else max(MIN_WIDTH, min(int(self.height), cap)),
            max_colors=colors,
            denoise=max(0, min(int(self.denoise), 3)),
            min_color_stitches=max(0, int(self.min_color_stitches)),
            brightness=_clampf(self.brightness),
            contrast=_clampf(self.contrast),
            saturation=_clampf(self.saturation),
            fabric_count=max(11, min(int(self.fabric_count), 28)),
            strands=max(1, min(int(self.strands), 3)),
            rotate=self.rotate % 360,
            max_side=cap,
            palette=self.palette if self.palette in PALETTE_IDS else "dmc",
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Params:
        """Build from a (possibly partial or outdated) dict; unknown keys are ignored."""
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (data or {}).items() if k in names})


def _clampf(v: float) -> float:
    return max(0.2, min(float(v), 3.0))
