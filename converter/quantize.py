"""Choosing DMC colours for the grid.

Two strategies:
* no colour limit: every cell gets its nearest DMC colour (CIEDE2000);
* with a limit K: weighted k-means in Lab finds K representative colours,
  each centre is snapped to its nearest DMC thread, duplicates are merged and,
  if fewer than K distinct threads remain, the cluster with the largest error is
  split again (up to K attempts). Finally every cell is matched to the nearest
  of the chosen threads.
"""

from __future__ import annotations

import numpy as np

from .color import ciede2000, nearest_ciede2000, rgb_to_lab


def unique_colors(rgb_cells: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unique RGB rows, inverse index and counts (used as a cache key for matching)."""
    packed = (
        rgb_cells[:, 0].astype(np.int32) << 16
        | rgb_cells[:, 1].astype(np.int32) << 8
        | rgb_cells[:, 2].astype(np.int32)
    )
    uniq, inverse, counts = np.unique(packed, return_inverse=True, return_counts=True)
    rgb = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], -1).astype(np.uint8)
    return rgb, inverse.ravel(), counts


def compress_colors(
    rgb_u: np.ndarray, lab_u: np.ndarray, counts: np.ndarray, bits: int = 5
) -> tuple[np.ndarray, np.ndarray]:
    """Merge near-identical colours (same top ``bits`` bits per channel).

    Returns (weighted mean Lab, summed counts). Photos have tens of thousands
    of unique colours; choosing threads on ~5-10k representatives is much
    faster and gives the same palette for practical purposes. The final
    per-cell matching still uses every exact colour.
    """
    shift = 8 - bits
    q = rgb_u.astype(np.int32) >> shift
    key = q[:, 0] << (2 * bits) | q[:, 1] << bits | q[:, 2]
    _, inv = np.unique(key, return_inverse=True)
    inv = inv.ravel()
    w = counts.astype(np.float64)
    total = np.bincount(inv, weights=w)
    lab = np.stack([np.bincount(inv, weights=lab_u[:, i] * w) for i in range(3)], -1)
    return lab / total[:, None], total


def kmeans(
    points: np.ndarray, weights: np.ndarray, k: int, seed: int = 0, iters: int = 20
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted k-means with k-means++ seeding. Returns (centres, labels).

    Deterministic for a given ``seed``.
    """
    rng = np.random.default_rng(seed)
    n = len(points)
    k = min(k, n)
    w = weights.astype(np.float64)
    centres = np.empty((k, 3))
    centres[0] = points[rng.choice(n, p=w / w.sum())]
    d2 = ((points - centres[0]) ** 2).sum(1)
    for i in range(1, k):
        prob = d2 * w
        total = prob.sum()
        idx = rng.choice(n, p=prob / total) if total > 0 else rng.integers(n)
        centres[i] = points[idx]
        d2 = np.minimum(d2, ((points - centres[i]) ** 2).sum(1))
    labels = np.zeros(n, dtype=np.int32)
    for _ in range(iters):
        dist = (points**2).sum(1)[:, None] - 2 * points @ centres.T + (centres**2).sum(1)[None, :]
        new_labels = dist.argmin(1).astype(np.int32)
        sums = np.zeros((k, 3))
        np.add.at(sums, new_labels, points * w[:, None])
        wsum = np.bincount(new_labels, weights=w, minlength=k)
        nonempty = wsum > 0
        centres[nonempty] = sums[nonempty] / wsum[nonempty, None]
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
    return centres, labels


def select_threads(
    lab_u: np.ndarray, counts: np.ndarray, palette_lab: np.ndarray, k: int, seed: int = 0
) -> np.ndarray:
    """Pick at most ``k`` distinct palette indices that represent the colours."""
    centres, _ = kmeans(lab_u, counts, k, seed=seed)
    chosen = list(dict.fromkeys(nearest_ciede2000(centres, palette_lab).tolist()))

    # Duplicates merged -> fewer than k threads. Split the worst cluster again.
    tried: set[int] = set()
    for _ in range(k):
        if len(chosen) >= k:
            break
        local = nearest_ciede2000(lab_u, palette_lab[chosen])
        err = ciede2000(lab_u, palette_lab[np.array(chosen)[local]]) * counts
        per_cluster = np.bincount(local, weights=err, minlength=len(chosen))
        target = next(
            (int(i) for i in np.argsort(per_cluster)[::-1] if chosen[int(i)] not in tried), None
        )
        if target is None:
            break
        tried.add(chosen[target])
        members = local == target
        if members.sum() < 2:
            continue
        sub, _ = kmeans(lab_u[members], counts[members], 2, seed=seed)
        for idx in nearest_ciede2000(sub, palette_lab).tolist():
            if idx not in chosen and len(chosen) < k:
                chosen.append(idx)
    return np.array(chosen[:k], dtype=np.int32)


def quantize(
    lab_cells: np.ndarray,
    rgb_cells: np.ndarray,
    palette_lab: np.ndarray,
    max_colors: int | None,
    seed: int = 0,
) -> np.ndarray:
    """Return a palette index (into ``palette_lab``) for every cell."""
    rgb_u, inverse, counts = unique_colors(rgb_cells)
    # Lab of unique colours: cells with identical RGB share one entry (cache).
    first = np.zeros(len(rgb_u), dtype=np.int64)
    first[inverse[::-1]] = np.arange(len(inverse))[::-1]
    lab_u = lab_cells[first]
    if max_colors is None or len(rgb_u) <= 0:
        return nearest_ciede2000(lab_u, palette_lab)[inverse]
    lab_c, counts_c = compress_colors(rgb_u, lab_u, counts)
    chosen = select_threads(lab_c, counts_c, palette_lab, max_colors, seed=seed)
    return chosen[nearest_ciede2000(lab_u, palette_lab[chosen])][inverse]


def quantize_flat(
    lab_cells: np.ndarray,
    rgb_cells: np.ndarray,
    ref_rgb: np.ndarray,
    palette_lab: np.ndarray,
    max_colors: int,
    seed: int = 0,
    min_share: float = 0.004,
) -> np.ndarray:
    """Colour choice for drawings and logos.

    Downscaling blends neighbouring flat colours along every edge, and k-means
    on the small grid happily spends palette slots on those blends. Here the
    threads are chosen from the full-resolution pixels ``ref_rgb`` instead,
    where edge blends are rare, and threads covering less than ``min_share`` of
    the picture are dropped. Grid cells then snap to the nearest remaining
    thread, so blended edge cells join one of the neighbouring flat colours.
    """
    ref_u, _, ref_counts = unique_colors(ref_rgb)
    ref_lab, ref_counts = compress_colors(ref_u, rgb_to_lab(ref_u), ref_counts)
    chosen = select_threads(ref_lab, ref_counts, palette_lab, max_colors, seed=seed)
    share = (
        np.bincount(
            nearest_ciede2000(ref_lab, palette_lab[chosen]),
            weights=ref_counts,
            minlength=len(chosen),
        )
        / ref_counts.sum()
    )
    keep = chosen[share >= min_share]
    if len(keep) < 2:
        keep = chosen[np.argsort(share)[::-1][:2]]
    rgb_u, inverse, _ = unique_colors(rgb_cells)
    return keep[nearest_ciede2000(rgb_to_lab(rgb_u), palette_lab[keep])][inverse]
