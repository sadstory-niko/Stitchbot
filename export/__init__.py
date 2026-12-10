"""Rendering of finished patterns: PNG chart, stitched preview, PDF, project JSON."""

from __future__ import annotations

import html
import math

from converter.pipeline import Pattern
from locales import t

from .pdf import PdfOptions, build_pdf, plan_pages, split_for_upload
from .project import from_project_dict, to_project_dict, to_project_json
from .render import render_chart, render_stitched, swatch, to_jpeg_bytes, to_png_bytes

__all__ = [
    "PdfOptions",
    "build_pdf",
    "from_project_dict",
    "legend_text",
    "plan_pages",
    "render_chart",
    "render_stitched",
    "split_for_upload",
    "swatch",
    "to_jpeg_bytes",
    "to_png_bytes",
    "to_project_dict",
    "to_project_json",
]


def legend_text(p: Pattern, lang: str = "ru", max_rows: int = 15) -> str:
    """Short HTML-safe summary for a Telegram message."""
    wcm, hcm = p.size_cm
    lines = [
        t(
            lang,
            "result_summary",
            w=p.width,
            h=p.height,
            wcm=wcm,
            hcm=hcm,
            ct=p.params.fabric_count,
            n=len(p.colors),
            stitches=p.total_stitches,
            skeins=p.meta.get("skeins_total", 0),
            brand=p.brand,
        ),
        "",
    ]
    for c in p.legend()[:max_rows]:
        lines.append(
            f"<code>{html.escape(c.symbol):>2}</code> {p.brand} <b>{html.escape(c.code)}</b> "
            f"{html.escape(c.label(lang))} · {c.count} · {math.ceil(c.skeins)}"
        )
    if len(p.colors) > max_rows:
        lines.append(t(lang, "result_more_colors", n=len(p.colors) - max_rows))
    return "\n".join(lines)
