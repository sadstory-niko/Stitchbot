"""Parameter menu: option lists, state changes and inline keyboards.

State is two plain dicts: ``params`` (converter.Params fields) and ``output``
(paper, pdf_mode, json). Keyboard callback data: ``"<ctx>|<cmd>|<arg>"`` where
ctx is ``s`` (current picture) or ``d`` (defaults from /settings).
"""

from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from converter.params import (
    MAX_COLORS,
    MAX_WIDTH,
    MIN_COLORS,
    MIN_WIDTH,
    PALETTE_IDS,
    Params,
)
from locales import t

WIDTHS = (30, 50, 80, 100, 150)
COLORS = (8, 16, 24, 32, 48)
FABRICS = (11, 14, 16, 18, 20, 28)
DITHERS = ("none", "fs", "atkinson")
MODES = ("photo", "drawing", "pixel")
PALETTES = PALETTE_IDS  # thread brands: "dmc", "gamma"
CYCLES: dict[str, tuple[Any, ...]] = {
    "rotate": (0, 90, 180, 270),
    "denoise": (0, 1, 2, 3),
    "strands": (1, 2, 3),
    "pdf_mode": ("color_symbols", "color", "bw_symbols"),
    "legend_sort": ("count", "code"),
    "paper": ("A4", "Letter"),
}
OUTPUT_KEYS = {"pdf_mode", "paper", "json"}
DEFAULT_OUTPUT: dict[str, Any] = {"pdf_mode": "color_symbols", "paper": "A4", "json": False}

# Steps for the "more/less" buttons under a result.
WIDTH_STEPS = (30, 50, 80, 100, 120, 150, 200, 250, 300, 400)
COLOR_STEPS = (4, 8, 12, 16, 24, 32, 40, 48, 64, 80, 100, 120)


def default_state(saved_params: dict | None, saved_output: dict | None) -> tuple[dict, dict]:
    params = Params.from_dict(saved_params).validated().to_dict()
    output = {
        **DEFAULT_OUTPUT,
        **{k: v for k, v in (saved_output or {}).items() if k in OUTPUT_KEYS},
    }
    return params, output


def _get(params: dict, output: dict, field: str) -> Any:
    return output.get(field) if field in OUTPUT_KEYS else params.get(field)


def _put(params: dict, output: dict, field: str, value: Any) -> None:
    (output if field in OUTPUT_KEYS else params)[field] = value


def apply(params: dict, output: dict, cmd: str, arg: str, max_width: int = MAX_WIDTH) -> bool:
    """Apply a menu command in place. Returns True if something changed."""
    if cmd == "set":
        field, _, raw = arg.partition("=")
        value: Any
        if field == "width":
            value = max(MIN_WIDTH, min(int(raw), max_width))
        elif field == "max_colors":
            value = None if raw == "none" else max(MIN_COLORS, min(int(raw), MAX_COLORS))
        elif field == "fabric_count":
            value = int(raw)
        elif (
            (field == "dither" and raw in DITHERS)
            or (field == "mode" and raw in MODES)
            or (field == "palette" and raw in PALETTES)
        ):
            value = raw
        else:
            return False
        changed = _get(params, output, field) != value
        _put(params, output, field, value)
        return changed
    if cmd == "tog" and arg in ("remove_bg", "json"):
        _put(params, output, arg, not _get(params, output, arg))
        return True
    if cmd == "cyc" and arg in CYCLES:
        options = CYCLES[arg]
        cur = _get(params, output, arg)
        i = options.index(cur) if cur in options else -1
        _put(params, output, arg, options[(i + 1) % len(options)])
        return True
    return False


def step(params: dict, what: str, direction: int, max_width: int = MAX_WIDTH) -> bool:
    """Bigger/smaller size or more/fewer colours (result buttons)."""
    if what == "size":
        steps = [s for s in WIDTH_STEPS if s <= max_width]
        cur = params.get("width", 100)
        nxt = [s for s in steps if (s > cur if direction > 0 else s < cur)]
        if not nxt:
            return False
        params["width"] = nxt[0] if direction > 0 else nxt[-1]
        return True
    if what == "colors":
        cur = params.get("max_colors")
        if cur is None:
            if direction > 0:
                return False
            params["max_colors"] = COLOR_STEPS[-1]
            return True
        nxt = [s for s in COLOR_STEPS if (s > cur if direction > 0 else s < cur)]
        if not nxt:
            if direction > 0:
                params["max_colors"] = None
                return True
            return False
        params["max_colors"] = nxt[0] if direction > 0 else nxt[-1]
        return True
    if what == "mode":
        cur = params.get("mode", "photo")
        params["mode"] = MODES[(MODES.index(cur) + 1) % len(MODES)]
        return True
    return False


def parse_custom(field: str, text: str, max_width: int = MAX_WIDTH) -> int | None:
    """Validate a number typed by the user. None = invalid input."""
    try:
        v = int(text.strip())
    except (ValueError, AttributeError):
        return None
    lo, hi = (MIN_WIDTH, max_width) if field == "width" else (MIN_COLORS, MAX_COLORS)
    return v if lo <= v <= hi else None


# ---------------------------------------------------------------- labels


def value_label(lang: str, field: str, value: Any) -> str:
    if field == "max_colors":
        return t(lang, "v_unlimited") if value is None else str(value)
    if field in ("dither", "mode", "pdf_mode", "legend_sort", "palette"):
        return t(lang, f"v_{field}_{value}")
    if field in ("remove_bg", "json"):
        return t(lang, "v_on" if value else "v_off")
    if field == "fabric_count":
        return f"{value} ct"
    if field == "rotate":
        return f"{value}°"
    return str(value)


def summary(lang: str, params: dict, output: dict) -> str:
    """Text above the menu: current parameters."""
    rows = [
        ("width", "b_width"),
        ("max_colors", "b_colors"),
        ("dither", "b_dither"),
        ("mode", "b_mode"),
        ("remove_bg", "b_bg"),
        ("fabric_count", "b_fabric"),
        ("palette", "b_palette"),
    ]
    return "\n".join(
        f"{t(lang, key)}: <b>{value_label(lang, f, _get(params, output, f))}</b>" for f, key in rows
    )


# ---------------------------------------------------------------- keyboards


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def main_menu(lang: str, ctx: str, params: dict, output: dict) -> InlineKeyboardMarkup:
    def lab(key: str, field: str) -> str:
        return f"{t(lang, key)}: {value_label(lang, field, _get(params, output, field))}"

    rows = [
        [
            _btn(lab("b_width", "width"), f"{ctx}|sub|width"),
            _btn(lab("b_colors", "max_colors"), f"{ctx}|sub|colors"),
        ],
        [
            _btn(lab("b_dither", "dither"), f"{ctx}|sub|dither"),
            _btn(lab("b_mode", "mode"), f"{ctx}|sub|mode"),
        ],
        [
            _btn(lab("b_bg", "remove_bg"), f"{ctx}|tog|remove_bg"),
            _btn(lab("b_fabric", "fabric_count"), f"{ctx}|sub|fabric"),
        ],
        [
            _btn(lab("b_palette", "palette"), f"{ctx}|sub|palette"),
            _btn(lab("b_rotate", "rotate"), f"{ctx}|cyc|rotate"),
        ],
        [_btn(t(lang, "b_more"), f"{ctx}|sub|more")],
    ]
    if ctx == "s":
        rows.append([_btn(t(lang, "b_preview"), "s|pv|"), _btn(t(lang, "b_go"), "s|go|")])
    else:
        rows.append([_btn(t(lang, "b_done"), "d|close|")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def submenu(lang: str, ctx: str, name: str, params: dict, output: dict) -> InlineKeyboardMarkup:
    def mark(selected: bool, text: str) -> str:
        return f"✓ {text}" if selected else text

    rows: list[list[InlineKeyboardButton]] = []
    if name == "width":
        cur = params.get("width")
        rows.append([_btn(mark(cur == w, str(w)), f"{ctx}|set|width={w}") for w in WIDTHS])
        rows.append([_btn(t(lang, "b_custom"), f"{ctx}|custom|width")])
    elif name == "colors":
        cur = params.get("max_colors")
        rows.append([_btn(mark(cur == c, str(c)), f"{ctx}|set|max_colors={c}") for c in COLORS])
        rows.append(
            [
                _btn(mark(cur is None, t(lang, "v_unlimited")), f"{ctx}|set|max_colors=none"),
                _btn(t(lang, "b_custom"), f"{ctx}|custom|max_colors"),
            ]
        )
    elif name == "dither":
        rows.append(
            [
                _btn(
                    mark(params.get("dither") == d, t(lang, f"v_dither_{d}")),
                    f"{ctx}|set|dither={d}",
                )
                for d in DITHERS
            ]
        )
    elif name == "mode":
        rows += [
            [_btn(mark(params.get("mode") == m, t(lang, f"v_mode_{m}")), f"{ctx}|set|mode={m}")]
            for m in MODES
        ]
    elif name == "palette":
        rows.append(
            [
                _btn(
                    mark(params.get("palette", "dmc") == pid, t(lang, f"v_palette_{pid}")),
                    f"{ctx}|set|palette={pid}",
                )
                for pid in PALETTES
            ]
        )
    elif name == "fabric":
        cur = params.get("fabric_count")
        rows.append(
            [_btn(mark(cur == f, f"{f} ct"), f"{ctx}|set|fabric_count={f}") for f in FABRICS]
        )
    elif name == "more":
        for field, key in (
            ("denoise", "b_denoise"),
            ("strands", "b_strands"),
            ("pdf_mode", "b_pdf_mode"),
            ("paper", "b_paper"),
            ("legend_sort", "b_legend_sort"),
        ):
            val = value_label(lang, field, _get(params, output, field))
            rows.append([_btn(f"{t(lang, key)}: {val}", f"{ctx}|cyc|{field}")])
        rows.append(
            [
                _btn(
                    f"{t(lang, 'b_json')}: {value_label(lang, 'json', output.get('json'))}",
                    f"{ctx}|tog|json",
                )
            ]
        )
    rows.append([_btn(t(lang, "b_back"), f"{ctx}|m|")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def result_menu(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _btn(t(lang, "b_colors_less"), "r|colors|-1"),
                _btn(t(lang, "b_colors_more"), "r|colors|1"),
            ],
            [_btn(t(lang, "b_size_less"), "r|size|-1"), _btn(t(lang, "b_size_more"), "r|size|1")],
            [_btn(t(lang, "b_other_mode"), "r|mode|1"), _btn(t(lang, "b_edit"), "r|edit|")],
        ]
    )


def language_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[_btn("🇷🇺 Русский", "lang|ru"), _btn("🇬🇧 English", "lang|en")]]
    )
