"""Picture -> cross-stitch pattern conversion core. Has no Telegram dependency."""

from .image_io import ImageLoadError, load_image, probe_image
from .palette import (
    PALETTES,
    Palette,
    Thread,
    brand_name,
    default_palette,
    get_palette,
    load_palette,
    palette_id,
)
from .params import Params
from .pipeline import Pattern, PatternColor, convert, convert_array

__all__ = [
    "PALETTES",
    "ImageLoadError",
    "Palette",
    "Params",
    "Pattern",
    "PatternColor",
    "Thread",
    "brand_name",
    "convert",
    "convert_array",
    "default_palette",
    "get_palette",
    "load_image",
    "load_palette",
    "palette_id",
    "probe_image",
]
