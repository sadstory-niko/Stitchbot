"""Error-diffusion dithering against a fixed set of DMC colours, in Lab space.

The quantisation error is measured in Lab (perceptual) instead of RGB.
For speed the per-pixel nearest colour uses Euclidean Lab distance (CIE76);
the palette here is already the small set of chosen threads, where the
difference to CIEDE2000 is negligible for dithering purposes.
"""

from __future__ import annotations

import numpy as np

# (dy, dx, weight)
_KERNELS: dict[str, tuple[tuple[int, int, float], ...]] = {
    "fs": ((0, 1, 7 / 16), (1, -1, 3 / 16), (1, 0, 5 / 16), (1, 1, 1 / 16)),
    # Atkinson diffuses only 6/8 of the error: crisper, less noisy result.
    "atkinson": tuple(
        (dy, dx, 1 / 8) for dy, dx in ((0, 1), (0, 2), (1, -1), (1, 0), (1, 1), (2, 0))
    ),
}


def dither(lab: np.ndarray, mask: np.ndarray, palette_lab: np.ndarray, method: str) -> np.ndarray:
    """Return an index into ``palette_lab`` for every cell (-1 where ``mask`` is False).

    ``lab`` is (H, W, 3). Error is never pushed into empty (transparent) cells.
    """
    kernel = _KERNELS[method]
    h, w, _ = lab.shape
    work = lab.astype(np.float64).copy()
    out = np.full((h, w), -1, dtype=np.int32)
    pal = np.asarray(palette_lab, dtype=np.float64)
    for y in range(h):
        row = work[y]
        for x in range(w):
            if not mask[y, x]:
                continue
            px = row[x]
            i = int(((pal - px) ** 2).sum(1).argmin())
            out[y, x] = i
            err = px - pal[i]
            for dy, dx, k in kernel:
                yy, xx = y + dy, x + dx
                if 0 <= xx < w and yy < h and mask[yy, xx]:
                    work[yy, xx] += err * k
    return out
