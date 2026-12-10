"""Safe image loading: format checks, EXIF orientation, alpha, size limits."""

from __future__ import annotations

import io
import warnings
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "MPO", "HEIF"}
MAX_INPUT_SIDE = 8000
MIN_INPUT_SIDE = 8

# Refuse absurd images before decoding them fully (decompression bombs).
Image.MAX_IMAGE_PIXELS = 100_000_000

try:  # HEIC/HEIF is optional: pip install pillow-heif
    from pillow_heif import register_heif_opener  # type: ignore[import-not-found]

    register_heif_opener()
    HEIF_SUPPORTED = True
except Exception:  # pragma: no cover - depends on optional package
    HEIF_SUPPORTED = False


class ImageLoadError(ValueError):
    """Raised for user-facing loading problems. ``code`` is a locale key."""

    def __init__(self, code: str, **details: object) -> None:
        super().__init__(code)
        self.code = code
        self.details = details


def load_image(
    src: str | Path | bytes, max_side: int = MAX_INPUT_SIDE, min_side: int = MIN_INPUT_SIDE
) -> tuple[np.ndarray, np.ndarray]:
    """Load an image and return ``(rgb uint8 HxWx3, alpha bool HxW)``.

    * EXIF orientation is applied.
    * GIF/animated images: only the first frame is used.
    * Images larger than ``max_side`` are shrunk on load (``draft`` for JPEG
      keeps memory low).
    * ``alpha`` is True where the pixel is opaque (alpha >= 128).
    """
    fp = io.BytesIO(src) if isinstance(src, bytes) else src
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(fp)
            fmt = img.format or ""
            if fmt not in SUPPORTED_FORMATS:
                raise ImageLoadError("err_format", format=fmt or "?")
            if fmt == "JPEG":
                img.draft("RGB", (max_side, max_side))
            img.seek(0)
            img.load()
    except ImageLoadError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ImageLoadError("err_too_many_pixels") from e
    except Exception as e:  # unreadable or truncated file
        raise ImageLoadError("err_unreadable") from e

    img = ImageOps.exif_transpose(img) or img
    if min(img.size) < min_side:
        raise ImageLoadError("err_too_small", min=min_side)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    rgba = img.convert("RGBA") if has_alpha else img.convert("RGB").convert("RGBA")
    arr = np.asarray(rgba)
    rgb = np.ascontiguousarray(arr[..., :3])
    alpha = arr[..., 3] >= 128
    return rgb, alpha


def probe_image(path: str | Path) -> tuple[int, int, str]:
    """Cheap check before queueing a job: readable, supported, not too small.

    Only the header is parsed (no full decode). Returns (width, height, format).
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as img:
                fmt = img.format or ""
                w, h = img.size
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ImageLoadError("err_too_many_pixels") from e
    except Exception as e:
        raise ImageLoadError("err_unreadable") from e
    if fmt not in SUPPORTED_FORMATS:
        raise ImageLoadError("err_format", format=fmt or "?")
    if min(w, h) < MIN_INPUT_SIDE:
        raise ImageLoadError("err_too_small", min=MIN_INPUT_SIDE)
    return w, h, fmt
