"""Colour science helpers: sRGB -> CIE Lab (D65) and the CIEDE2000 difference.

Everything is vectorised with numpy and works on arrays of shape (..., 3).
The formulas follow:
  * IEC 61966-2-1 (sRGB transfer function and matrix),
  * G. Sharma, W. Wu, E. Dalal, "The CIEDE2000 Color-Difference Formula:
    Implementation Notes, Supplementary Test Data, and Mathematical Observations",
    Color Research & Application, 2005.
They are deliberately written step by step so they can be ported to Swift as is.
"""

from __future__ import annotations

import numpy as np

# D65 reference white (2° observer), the white point of sRGB.
_WHITE = np.array([0.95047, 1.0, 1.08883])

_RGB_TO_XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ]
)


def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    """sRGB values in 0..255 -> linear light in 0..1."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB (0..255, shape (..., 3)) to CIE L*a*b* (D65)."""
    lin = srgb_to_linear(rgb)
    xyz = lin @ _RGB_TO_XYZ.T
    t = xyz / _WHITE
    eps = 216 / 24389  # (6/29)^3
    kappa = 24389 / 27
    f = np.where(t > eps, np.cbrt(t), (kappa * t + 16) / 116)
    lab = np.empty_like(f)
    lab[..., 0] = 116 * f[..., 1] - 16
    lab[..., 1] = 500 * (f[..., 0] - f[..., 1])
    lab[..., 2] = 200 * (f[..., 1] - f[..., 2])
    return lab


def lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    """Inverse of :func:`rgb_to_lab`; returns uint8 sRGB clipped to gamut."""
    lab = np.asarray(lab, dtype=np.float64)
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], axis=-1)
    eps3 = 6 / 29
    t = np.where(f > eps3, f**3, 3 * eps3**2 * (f - 4 / 29))
    xyz = t * _WHITE
    lin = xyz @ np.linalg.inv(_RGB_TO_XYZ).T
    lin = np.clip(lin, 0, 1)
    c = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(np.round(c * 255), 0, 255).astype(np.uint8)


def ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """CIEDE2000 colour difference with kL = kC = kH = 1.

    ``lab1`` and ``lab2`` broadcast against each other, e.g. (N, 1, 3) vs (1, M, 3)
    gives an (N, M) distance matrix.
    """
    lab1 = np.asarray(lab1, dtype=np.float64)
    lab2 = np.asarray(lab2, dtype=np.float64)
    L1, a1, b1 = lab1[..., 0], lab1[..., 1], lab1[..., 2]
    L2, a2, b2 = lab2[..., 0], lab2[..., 1], lab2[..., 2]

    # Step 1: adjust a* so that neutral colours stay neutral (G factor).
    C1 = np.hypot(a1, b1)
    C2 = np.hypot(a2, b2)
    Cbar7 = ((C1 + C2) / 2) ** 7
    G = 0.5 * (1 - np.sqrt(Cbar7 / (Cbar7 + 25.0**7)))
    a1p = (1 + G) * a1
    a2p = (1 + G) * a2
    C1p = np.hypot(a1p, b1)
    C2p = np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360

    # Step 2: differences in lightness, chroma and hue.
    dLp = L2 - L1
    dCp = C2p - C1p
    cprod = C1p * C2p
    dh = h2p - h1p
    dh = np.where(dh > 180, dh - 360, dh)
    dh = np.where(dh < -180, dh + 360, dh)
    dh = np.where(cprod == 0, 0.0, dh)
    dHp = 2 * np.sqrt(cprod) * np.sin(np.radians(dh / 2))

    # Step 3: weighting functions.
    Lbar = (L1 + L2) / 2
    Cbarp = (C1p + C2p) / 2
    hsum = h1p + h2p
    hbar = np.where(
        np.abs(h1p - h2p) <= 180,
        hsum / 2,
        np.where(hsum < 360, (hsum + 360) / 2, (hsum - 360) / 2),
    )
    hbar = np.where(cprod == 0, hsum, hbar)
    T = (
        1
        - 0.17 * np.cos(np.radians(hbar - 30))
        + 0.24 * np.cos(np.radians(2 * hbar))
        + 0.32 * np.cos(np.radians(3 * hbar + 6))
        - 0.20 * np.cos(np.radians(4 * hbar - 63))
    )
    dtheta = 30 * np.exp(-(((hbar - 275) / 25) ** 2))
    Cbarp7 = Cbarp**7
    RC = 2 * np.sqrt(Cbarp7 / (Cbarp7 + 25.0**7))
    SL = 1 + 0.015 * (Lbar - 50) ** 2 / np.sqrt(20 + (Lbar - 50) ** 2)
    SC = 1 + 0.045 * Cbarp
    SH = 1 + 0.015 * Cbarp * T
    RT = -np.sin(np.radians(2 * dtheta)) * RC

    tL = dLp / SL
    tC = dCp / SC
    tH = dHp / SH
    return np.sqrt(tL**2 + tC**2 + tH**2 + RT * tC * tH)


def _prefilter_space(lab: np.ndarray) -> np.ndarray:
    """Lab with compressed chroma, C' = ln(1 + 0.045 C) / 0.045.

    0.045 C is the chroma weighting S_C of CIEDE2000, so Euclidean distance in
    this space approximates CIEDE2000 much better than plain Lab (which over-
    states differences between saturated colours). Used only to shortlist
    candidates; the final choice is always exact CIEDE2000.
    """
    lab = np.asarray(lab, dtype=np.float64)
    c = np.hypot(lab[..., 1], lab[..., 2])
    scale = np.where(c > 1e-9, np.log1p(0.045 * c) / 0.045 / np.maximum(c, 1e-9), 1.0)
    return np.stack([lab[..., 0], lab[..., 1] * scale, lab[..., 2] * scale], -1)


def nearest_ciede2000(
    lab: np.ndarray, palette_lab: np.ndarray, candidates: int = 48, chunk: int = 8000
) -> np.ndarray:
    """Index of the closest palette colour (CIEDE2000) for every row of ``lab`` (N, 3).

    Exact CIEDE2000 against hundreds of colours for every pixel is expensive,
    so we first shortlist the ``candidates`` closest colours by Euclidean
    distance in :func:`_prefilter_space` (cheap matrix maths) and then pick the
    best of those by exact CIEDE2000. On the DMC palette 48 candidates give the
    exact answer (verified against brute force in the tests). Palettes with no
    more than ``candidates`` colours are searched exhaustively.
    """
    lab = np.asarray(lab, dtype=np.float64).reshape(-1, 3)
    pal = np.asarray(palette_lab, dtype=np.float64)
    k = min(candidates, len(pal))
    out = np.empty(len(lab), dtype=np.int32)
    pal_w = _prefilter_space(pal)
    pal_sq = (pal_w**2).sum(1)
    for start in range(0, len(lab), chunk):
        part = lab[start : start + chunk]
        if k < len(pal):
            pw = _prefilter_space(part)
            d2 = (pw**2).sum(1)[:, None] - 2 * pw @ pal_w.T + pal_sq[None, :]
            cand = np.argpartition(d2, k - 1, axis=1)[:, :k]
        else:
            cand = np.broadcast_to(np.arange(len(pal)), (len(part), len(pal)))
        de = ciede2000(part[:, None, :], pal[cand])
        out[start : start + chunk] = cand[np.arange(len(part)), de.argmin(1)]
    return out
