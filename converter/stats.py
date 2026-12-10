"""Physical size and thread consumption estimates."""

from __future__ import annotations

import math

CM_PER_INCH = 2.54
# One DMC six-strand skein: 8 m of 6 strands = 48 m of single strand.
SKEIN_STRAND_CM = 8 * 100 * 6
# Thread length per full cross, in cell sides: two diagonals (2*sqrt(2)) plus
# two short moves on the back (~2), times a 1.5 allowance for starting/ending
# tails and travel between stitches. Gives ~1800 stitches per skein at 14 ct
# with 2 strands, in line with the usual rule of thumb.
_CROSS_FACTOR = (2 * math.sqrt(2) + 2) * 1.5


def size_cm(cells: int, fabric_count: int) -> float:
    return round(cells / fabric_count * CM_PER_INCH, 1)


def thread_cm(stitches: int, fabric_count: int, strands: int) -> float:
    cell_cm = CM_PER_INCH / fabric_count
    return stitches * _CROSS_FACTOR * cell_cm * strands


def skeins(stitches: int, fabric_count: int, strands: int) -> float:
    """Skeins needed (fractional; round up when buying)."""
    return thread_cm(stitches, fabric_count, strands) / SKEIN_STRAND_CM
