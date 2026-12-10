"""Noise cleanup, rare-colour merging and background removal on the index grid.

Grid convention everywhere: int array (H, W), -1 = empty cell (no stitch).
"""

from __future__ import annotations

import numpy as np

from .color import ciede2000

_OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _neighbours(grid: np.ndarray) -> np.ndarray:
    """(H, W, 8) array with the 8 neighbours of every cell (-1 outside the grid)."""
    pad = np.pad(grid, 1, constant_values=-1)
    h, w = grid.shape
    return np.stack([pad[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] for dy, dx in _OFFSETS], -1)


def remove_noise(grid: np.ndarray, level: int, passes: int = 2) -> np.ndarray:
    """Replace stray cells by the majority colour of their neighbours.

    ``level`` n (1..3): a cell is "stray" when fewer than n of its 8 neighbours
    have the same colour. 1 = only completely isolated cells, 3 = also thin
    1-cell lines and small specks. 0 disables the cleanup.
    """
    if level <= 0:
        return grid
    g = grid.copy()
    for _ in range(passes):
        nb = _neighbours(g)
        same = (nb == g[..., None]).sum(-1)
        stray = (g >= 0) & (same < level)
        if not stray.any():
            break
        ys, xs = np.nonzero(stray)
        cand = nb[ys, xs]  # (M, 8)
        # Majority vote among non-empty neighbours (ties -> first seen).
        votes = np.stack([((cand == cand[:, j : j + 1]) & (cand >= 0)).sum(1) for j in range(8)], 1)
        votes[cand < 0] = -1
        best = cand[np.arange(len(cand)), votes.argmax(1)]
        best_votes = votes.max(1)
        # Only replace when the winner is more common than the cell's own colour.
        ok = (best >= 0) & (best_votes > same[ys, xs])
        g[ys[ok], xs[ok]] = best[ok]
    return g


def merge_rare(grid: np.ndarray, palette_lab: np.ndarray, min_count: int) -> np.ndarray:
    """Recolour cells of colours used fewer than ``min_count`` times.

    They get the nearest (CIEDE2000) colour among the colours that stay.
    """
    if min_count <= 1:
        return grid
    used, counts = np.unique(grid[grid >= 0], return_counts=True)
    keep = used[counts >= min_count]
    drop = used[counts < min_count]
    if len(keep) == 0 or len(drop) == 0:
        return grid
    de = ciede2000(palette_lab[drop][:, None, :], palette_lab[keep][None, :, :])
    mapping = dict(zip(drop.tolist(), keep[de.argmin(1)].tolist(), strict=True))
    g = grid.copy()
    for src, dst in mapping.items():
        g[grid == src] = dst
    return g


def background_mask(lab: np.ndarray, mask: np.ndarray, threshold: float = 10.0) -> np.ndarray:
    """Cells that belong to a uniform background touching the image border.

    The background colour is the median Lab of the border cells; every cell
    within ``threshold`` CIEDE2000 of it and connected to the border (4-way) is
    treated as background. This is a simple, dependency-free approach that
    works well for logos, cartoons and studio shots on a plain backdrop.
    """
    border = np.zeros_like(mask)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True
    border &= mask
    if not border.any():
        return np.zeros_like(mask)
    bg = np.median(lab[border], axis=0)
    similar = (ciede2000(lab, bg) < threshold) & mask
    region = similar & border
    while True:  # flood fill by repeated dilation
        grown = region.copy()
        grown[1:, :] |= region[:-1, :]
        grown[:-1, :] |= region[1:, :]
        grown[:, 1:] |= region[:, :-1]
        grown[:, :-1] |= region[:, 1:]
        grown &= similar
        if np.array_equal(grown, region):
            return region
        region = grown
