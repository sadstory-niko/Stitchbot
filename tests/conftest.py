"""Shared fixtures: control images generated in code (no binary files in the repo)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def png_bytes(img: Image.Image, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture
def gradient() -> Image.Image:
    x = np.linspace(0, 255, 400)
    y = np.linspace(0, 255, 300)
    xx, yy = np.meshgrid(x, y)
    arr = np.stack([xx, yy, 255 - xx], -1).astype(np.uint8)
    return Image.fromarray(arr)


@pytest.fixture
def logo() -> Image.Image:
    """Red disc with a white bar on a transparent background."""
    im = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((30, 30, 270, 270), fill=(220, 40, 60, 255))
    d.rectangle((120, 90, 180, 210), fill=(255, 255, 255, 255))
    return im


@pytest.fixture
def pixel_art() -> Image.Image:
    """A 16x12 pixel-art picture upscaled 10x with nearest neighbour."""
    rng = np.random.default_rng(7)
    pal = np.array([[0, 0, 0], [255, 255, 255], [230, 50, 50], [40, 160, 60], [50, 80, 220]])
    grid = rng.integers(0, len(pal), (12, 16))
    return Image.fromarray(pal[grid].astype(np.uint8)).resize((160, 120), Image.Resampling.NEAREST)


@pytest.fixture
def photo() -> Image.Image:
    """Noisy, smooth 'photo-like' picture."""
    rng = np.random.default_rng(1)
    yy, xx = np.mgrid[0:240, 0:320]
    arr = np.stack(
        [
            128 + 100 * np.sin(xx / 40),
            128 + 100 * np.cos(yy / 30),
            128 + 80 * np.sin((xx + yy) / 50),
        ],
        -1,
    )
    arr += rng.normal(0, 12, arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
