"""Thread palettes (DMC, Gamma): loading, validation and a cached Lab representation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .color import rgb_to_lab

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_PALETTE_PATH = DATA_DIR / "dmc_colors.json"

# Palette id -> (file, brand shown to users). The first one is the default.
PALETTES: dict[str, tuple[str, str]] = {
    "dmc": ("dmc_colors.json", "DMC"),
    "gamma": ("gamma_colors.json", "Gamma"),
}
DEFAULT_PALETTE_ID = "dmc"

_HEX_RE = re.compile(r"^#[0-9A-F]{6}$")
_CODE_RE = re.compile(r"^(\d{1,4}|B5200|BLANC|ECRU)$")


class PaletteError(ValueError):
    """The palette file is malformed."""


@dataclass(frozen=True)
class Thread:
    code: str
    name_en: str
    name_ru: str | None
    hex: str
    dmc: str | None = None  # closest DMC number (only for non-DMC palettes)

    @property
    def rgb(self) -> tuple[int, int, int]:
        h = self.hex.lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    def name(self, lang: str = "en") -> str:
        if lang == "ru" and self.name_ru:
            return self.name_ru
        return self.name_en


@dataclass(frozen=True)
class Palette:
    threads: tuple[Thread, ...]
    rgb: np.ndarray  # (N, 3) uint8
    lab: np.ndarray  # (N, 3) float64
    brand: str = "DMC"

    def __len__(self) -> int:
        return len(self.threads)

    def find(self, code: str) -> int | None:
        """Index of a thread by number, case-insensitive ("ecru" == "ECRU").

        Leading zeros are optional ("1" finds Gamma "0001", "7" finds DMC "07").
        """
        key = code.strip().upper()
        for i, t in enumerate(self.threads):
            if t.code == key:
                return i
        if key.isdigit():
            for i, t in enumerate(self.threads):
                if t.code.isdigit() and int(t.code) == int(key):
                    return i
        return None


def validate_palette_dict(data: dict) -> list[str]:
    """Return a list of problems in a palette JSON document (empty = valid)."""
    errors: list[str] = []
    if data.get("format_version") != 1:
        errors.append("format_version must be 1")
    colors = data.get("colors")
    if not isinstance(colors, list) or not colors:
        return errors + ["colors must be a non-empty list"]
    seen: set[str] = set()
    for i, c in enumerate(colors):
        code = c.get("code")
        if not isinstance(code, str) or not _CODE_RE.match(code):
            errors.append(f"#{i}: bad code {code!r}")
        elif code in seen:
            errors.append(f"#{i}: duplicate code {code}")
        else:
            seen.add(code)
        if not isinstance(c.get("name_en"), str) or not c["name_en"]:
            errors.append(f"#{i}: name_en missing")
        if c.get("name_ru") is not None and not isinstance(c["name_ru"], str):
            errors.append(f"#{i}: name_ru must be string or null")
        hx = c.get("hex")
        if not isinstance(hx, str) or not _HEX_RE.match(hx):
            errors.append(f"#{i}: bad hex {hx!r}")
    return errors


def _best_dmc(c: dict) -> str | None:
    for a in c.get("dmc_analogs") or ():
        if a.get("match") in ("close", "similar"):
            return a["dmc"]
    return None


def load_palette(path: str | Path = DEFAULT_PALETTE_PATH) -> Palette:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = validate_palette_dict(data)
    if errors:
        raise PaletteError("; ".join(errors[:10]))
    threads = tuple(
        Thread(c["code"], c["name_en"], c.get("name_ru"), c["hex"], _best_dmc(c))
        for c in data["colors"]
    )
    rgb = np.array([t.rgb for t in threads], dtype=np.uint8)
    return Palette(threads=threads, rgb=rgb, lab=rgb_to_lab(rgb), brand=data.get("brand") or "DMC")


def palette_id(value: str | None) -> str:
    """Normalise a palette id; unknown or missing values fall back to DMC."""
    v = (value or "").strip().lower()
    return v if v in PALETTES else DEFAULT_PALETTE_ID


def brand_name(value: str | None) -> str:
    """Brand shown to users for a palette id ("dmc" -> "DMC", "gamma" -> "Gamma")."""
    return PALETTES[palette_id(value)][1]


def get_palette(value: str | None = DEFAULT_PALETTE_ID) -> Palette:
    """A bundled palette by id, loaded once per process (Lab is computed once)."""
    return _bundled(palette_id(value))


@lru_cache(maxsize=len(PALETTES))
def _bundled(pid: str) -> Palette:
    return load_palette(DATA_DIR / PALETTES[pid][0])


def default_palette() -> Palette:
    """The bundled DMC palette."""
    return get_palette(DEFAULT_PALETTE_ID)
