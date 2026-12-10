"""Symbol set for pattern cells: at least 120 easily distinguishable glyphs."""

from __future__ import annotations

import json
from functools import lru_cache
from itertools import product

from .palette import DATA_DIR


@lru_cache(maxsize=1)
def symbol_set() -> tuple[str, ...]:
    data = json.loads((DATA_DIR / "symbols.json").read_text(encoding="utf-8"))
    excluded = set(data["excluded"])
    syms = tuple(s for s in data["symbols"] if s not in excluded)
    if len(set(syms)) != len(syms):
        raise ValueError("symbols.json contains duplicates")
    return syms


def assign_symbols(n: int) -> list[str]:
    """Symbols for ``n`` colours. Pass colours sorted by frequency (most used first)
    so the most common colours get the most legible glyphs.

    Beyond the single-glyph set (only reachable with "no colour limit") we fall
    back to two-character combinations (upper-case letter + digit/lower-case letter).
    """
    base = list(symbol_set())
    if n <= len(base):
        return base[:n]
    letters = [s for s in base if s.isascii() and s.isalpha() and s.isupper()]
    seconds = [s for s in base if s.isdigit()] + [s for s in base if s.isascii() and s.islower()]
    # 20 letters x 18 second chars = 360 extra, then letter pairs (20 x 20 = 400):
    # enough for the whole DMC (489) and Gamma (598) palettes.
    extra = [a + b for a, b in product(letters, seconds)]
    extra += [a + b for a, b in product(letters, letters)]
    out = base + extra
    if n > len(out):
        raise ValueError(f"too many colours for symbols: {n}")
    return out[:n]
