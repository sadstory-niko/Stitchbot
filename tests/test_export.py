import io
import json
import re

import numpy as np
import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4, landscape, portrait

from converter import Params, convert
from export import (
    PdfOptions,
    build_pdf,
    from_project_dict,
    legend_text,
    plan_pages,
    render_chart,
    render_stitched,
    split_for_upload,
    to_png_bytes,
    to_project_json,
)
from export.pdf import _legend_page_count

from .conftest import png_bytes


def page_count(pdf: bytes) -> int:
    return int(re.search(rb"/Count (\d+)", pdf).group(1))


@pytest.fixture
def pattern(photo):
    return convert(png_bytes(photo), Params(width=130, max_colors=20))


def test_page_plan_covers_chart_with_overlap():
    land, tiles = plan_pages(130, 98, PdfOptions())
    assert land  # wider than tall -> landscape, 80x60 cells per page
    covered = np.zeros((98, 130), bool)
    for t in tiles:
        assert t.x1 - t.x0 <= 80 and t.y1 - t.y0 <= 60
        covered[t.y0 : t.y1, t.x0 : t.x1] = True
    assert covered.all()
    assert tiles[1].x0 == 78  # 2-cell overlap
    land, tiles = plan_pages(50, 70, PdfOptions())
    assert not land and len(tiles) == 1


@pytest.mark.parametrize("mode", ["color_symbols", "color", "bw_symbols"])
def test_pdf_pages(pattern, mode):
    opts = PdfOptions(mode=mode, lang="en")
    pdf = build_pdf(pattern, opts)
    assert pdf.startswith(b"%PDF")
    land, tiles = plan_pages(pattern.width, pattern.height, opts)
    size = landscape(A4) if land else portrait(A4)
    assert page_count(pdf) == 1 + len(tiles) + _legend_page_count(pattern, size)
    assert len(pdf) < 50 * 1024 * 1024


def test_pdf_legend_lists_every_colour(pattern):
    pytest.importorskip("pypdf")
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(build_pdf(pattern, PdfOptions(lang="en"))))
    legend = reader.pages[-1].extract_text()
    for c in pattern.colors:
        assert c.code in legend


def test_split_small_pdf_is_untouched(pattern):
    pdf = build_pdf(pattern)
    assert split_for_upload(pdf) == [pdf]


def test_split_big_pdf():
    pytest.importorskip("pypdf")
    pat = convert(png_bytes(Image.new("RGB", (300, 300), (10, 200, 30))), Params(width=200))
    pdf = build_pdf(pat)
    parts = split_for_upload(pdf, limit=len(pdf) // 3)
    assert len(parts) >= 2
    assert sum(page_count(p) for p in parts) == page_count(pdf)


def test_png_chart_and_preview(pattern):
    img = render_chart(pattern)
    assert img.width > pattern.width * 8 and img.height > pattern.height * 8
    assert to_png_bytes(img).startswith(b"\x89PNG")
    look = render_stitched(pattern, max_px=800)
    assert max(look.size) <= 800


def test_project_json_roundtrip(pattern):
    data = json.loads(to_project_json(pattern))
    assert data["format_version"] == 1
    assert len(data["palette"]) == len(pattern.colors)
    back = from_project_dict(data)
    assert np.array_equal(back.grid, pattern.grid)
    assert [c.code for c in back.colors] == [c.code for c in pattern.colors]


def test_legend_text_escapes_and_summarises(pattern):
    text = legend_text(pattern, "ru")
    assert str(pattern.width) in text and "DMC" in text
    assert "<script" not in text


def test_transparent_cells_not_counted(logo):
    pat = convert(png_bytes(logo), Params(width=40, max_colors=4, mode="drawing"))
    assert sum(c.count for c in pat.colors) == pat.total_stitches < 40 * 40
    build_pdf(pat)  # empty cells must render fine


def test_gamma_pattern_exports(photo):
    pat = convert(png_bytes(photo), Params(width=40, max_colors=12, palette="gamma"))
    assert pat.brand == "Gamma"
    assert all(len(c.code) == 4 for c in pat.colors)
    text = legend_text(pat, "ru")
    assert "Gamma" in text and " DMC <b>" not in text
    data = json.loads(to_project_json(pat))
    assert data["brand"] == "Gamma" and data["params"]["palette"] == "gamma"
    back = from_project_dict(data)
    assert back.brand == "Gamma"
    assert [c.dmc for c in back.colors] == [c.dmc for c in pat.colors]
    pdf = build_pdf(pat, PdfOptions(lang="ru"))
    assert pdf.startswith(b"%PDF")
