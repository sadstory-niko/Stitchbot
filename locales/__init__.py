"""User-facing texts in Russian and English, loaded from JSON files next to this module."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

LANGS = ("ru", "en")
DEFAULT_LANG = "ru"
_DIR = Path(__file__).resolve().parent


@cache
def _load(lang: str) -> dict[str, str]:
    return json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def pick_lang(code: str | None) -> str:
    """Map a Telegram ``language_code`` (e.g. "ru", "en-GB", "uk") to a supported language."""
    if not code:
        return DEFAULT_LANG
    base = code.split("-")[0].lower()
    if base in LANGS:
        return base
    return "ru" if base in ("uk", "be", "kk") else "en"


def t(lang: str, key: str, **kwargs: object) -> str:
    """Translated text; falls back to Russian, then to the key itself."""
    text = _load(lang if lang in LANGS else DEFAULT_LANG).get(key)
    if text is None:
        text = _load(DEFAULT_LANG).get(key, key)
    return text.format(**kwargs) if kwargs else text
