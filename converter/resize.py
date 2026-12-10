"""Pre-processing and resizing of the source picture down to the stitch grid."""

from __future__ import annotations

import math
from functools import reduce

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

from .params import Params


def preprocess(rgb: np.ndarray, alpha: np.ndarray, p: Params) -> tuple[np.ndarray, np.ndarray]:
    """Rotation, optional square crop, brightness/contrast/saturation, sharpening."""
    img = Image.fromarray(rgb)
    a = Image.fromarray(alpha.astype(np.uint8) * 255)
    if p.rotate:
        # PIL rotates counter-clockwise; our parameter is clockwise.
        img = img.rotate(-p.rotate, expand=True)
        a = a.rotate(-p.rotate, expand=True)
    if p.crop == "square":
        w, h = img.size
        s = min(w, h)
        box = ((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)
        img, a = img.crop(box), a.crop(box)
    if p.mode != "pixel":
        if p.brightness != 1.0:
            img = ImageEnhance.Brightness(img).enhance(p.brightness)
        if p.contrast != 1.0:
            img = ImageEnhance.Contrast(img).enhance(p.contrast)
        if p.saturation != 1.0:
            img = ImageEnhance.Color(img).enhance(p.saturation)
        if p.mode == "photo":
            img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=3))
    return np.asarray(img), np.asarray(a) >= 128


def target_size(src_w: int, src_h: int, p: Params) -> tuple[int, int]:
    """Grid size in cells, keeping aspect ratio unless a height is given."""
    w = p.width
    h = p.height if p.height else max(1, round(w * src_h / src_w))
    if h > p.max_side:  # very tall picture: fit the height instead
        h = p.max_side
        if not p.height:
            w = max(1, round(h * src_w / src_h))
    return w, h


def resize_to_grid(rgb: np.ndarray, alpha: np.ndarray, p: Params) -> tuple[np.ndarray, np.ndarray]:
    """Shrink to the stitch grid. Returns (rgb uint8 HxWx3, opaque mask HxW)."""
    if p.mode == "pixel":
        return _pixel_art(rgb, alpha, p)
    h0, w0 = alpha.shape
    w, h = target_size(w0, h0, p)
    method = Image.Resampling.LANCZOS if p.mode == "photo" else Image.Resampling.BOX
    a = alpha.astype(np.float32)
    if a.all():
        out = np.asarray(Image.fromarray(rgb).resize((w, h), method))
        return out, np.ones((h, w), dtype=bool)
    # Premultiply so transparent pixels (often black) do not bleed into edges.
    prem = rgb.astype(np.float32) * a[..., None]
    chans = [
        np.asarray(Image.fromarray(prem[..., c]).resize((w, h), Image.Resampling.BOX))
        for c in range(3)
    ]
    a_small = np.asarray(Image.fromarray(a).resize((w, h), Image.Resampling.BOX))
    safe = np.maximum(a_small, 1e-6)[..., None]
    out = np.clip(np.stack(chans, -1) / safe, 0, 255).round().astype(np.uint8)
    return out, a_small >= 0.5


def detect_pixel_size(rgb: np.ndarray, tol: int = 24) -> tuple[int, int]:
    """Estimate the size of one 'art pixel' in an upscaled pixel-art picture.

    We find the columns (rows) where colour changes noticeably anywhere in the
    image; block size is the greatest common divisor of the gaps between them.
    Exact integer upscales give the scale factor; anything else gives 1.
    """

    def axis_block(diff: np.ndarray) -> int:
        edges = np.flatnonzero(diff)
        if len(edges) < 2:
            return 1
        gaps = np.diff(np.concatenate([[-1], edges]))  # include gap from the border
        gaps = gaps[gaps > 0]
        return max(1, reduce(math.gcd, (int(g) for g in gaps)))

    x = rgb.astype(np.int16)
    dx = (np.abs(np.diff(x, axis=1)).sum(-1) > tol).any(axis=0)
    dy = (np.abs(np.diff(x, axis=0)).sum(-1) > tol).any(axis=1)
    return axis_block(dx), axis_block(dy)


def _pixel_art(rgb: np.ndarray, alpha: np.ndarray, p: Params) -> tuple[np.ndarray, np.ndarray]:
    bx, by = detect_pixel_size(rgb)
    # Sample the centre of every art pixel (nearest neighbour).
    ys = np.arange(by // 2, rgb.shape[0], by)
    xs = np.arange(bx // 2, rgb.shape[1], bx)
    small = rgb[np.ix_(ys, xs)]
    small_a = alpha[np.ix_(ys, xs)]
    h0, w0 = small_a.shape
    if w0 <= p.width and h0 <= p.max_side and not p.height:
        return small, small_a
    w, h = target_size(w0, h0, p)
    near = Image.Resampling.NEAREST
    out = np.asarray(Image.fromarray(small).resize((w, h), near))
    out_a = np.asarray(Image.fromarray(small_a.astype(np.uint8)).resize((w, h), near)) > 0
    return out, out_a
