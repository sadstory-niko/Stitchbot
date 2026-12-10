import time

import numpy as np
import pytest
from PIL import Image

from converter import ImageLoadError, Params, convert, load_image, probe_image
from converter.cleanup import background_mask, merge_rare, remove_noise
from converter.color import rgb_to_lab
from converter.dither import dither
from converter.resize import detect_pixel_size

from .conftest import png_bytes


def test_size_follows_aspect_ratio(gradient):
    p = convert(png_bytes(gradient), Params(width=80, max_colors=16))
    assert (p.width, p.height) == (80, 60)
    assert p.grid.shape == (60, 80)
    assert p.total_stitches == 80 * 60


def test_manual_height_and_cap(gradient):
    p = convert(png_bytes(gradient), Params(width=50, height=20, max_colors=8))
    assert (p.width, p.height) == (50, 20)
    p = convert(png_bytes(gradient), Params(width=1000, max_colors=8))
    assert p.width == 400


@pytest.mark.parametrize("k", [2, 8, 16, 32])
def test_colour_limit_respected(photo, k):
    p = convert(png_bytes(photo), Params(width=60, max_colors=k))
    assert 1 <= len(p.colors) <= k
    assert set(np.unique(p.grid)) <= set(range(len(p.colors)))


def test_colour_limit_uses_most_slots(photo):
    p = convert(png_bytes(photo), Params(width=80, max_colors=24))
    assert len(p.colors) >= 20  # duplicates are split again, not silently lost


def test_unlimited_uses_dmc_only(gradient):
    from converter import default_palette

    p = convert(png_bytes(gradient), Params(width=60, max_colors=None))
    codes = {t.code for t in default_palette().threads}
    assert all(c.code in codes for c in p.colors)
    assert len(p.colors) > 32


def test_gamma_palette_uses_gamma_only(gradient):
    from converter import get_palette

    p = convert(png_bytes(gradient), Params(width=50, max_colors=16, palette="gamma"))
    codes = {t.code for t in get_palette("gamma").threads}
    assert p.colors and all(c.code in codes for c in p.colors)
    d = convert(png_bytes(gradient), Params(width=50, max_colors=16))
    assert {c.code for c in d.colors} != {c.code for c in p.colors}


def test_unknown_palette_falls_back_to_dmc():
    assert Params(palette="anchor").validated().palette == "dmc"
    assert Params.from_dict({}).palette == "dmc"


def test_symbols_unique_and_sorted_by_count(photo):
    p = convert(png_bytes(photo), Params(width=60, max_colors=20))
    assert len({c.symbol for c in p.colors}) == len(p.colors)
    counts = [c.count for c in p.colors]
    assert counts == sorted(counts, reverse=True)
    assert sum(counts) == p.total_stitches


@pytest.mark.parametrize("method", ["fs", "atkinson"])
def test_dithering(photo, method):
    plain = convert(png_bytes(photo), Params(width=60, max_colors=8))
    dith = convert(png_bytes(photo), Params(width=60, max_colors=8, dither=method))
    assert len(dith.colors) <= 8
    assert not np.array_equal(plain.grid, dith.grid)


def test_dither_function_keeps_mask():
    lab = rgb_to_lab(np.full((5, 5, 3), 128, np.uint8))
    pal = rgb_to_lab(np.array([[0, 0, 0], [255, 255, 255]]))
    mask = np.ones((5, 5), bool)
    mask[2, 2] = False
    out = dither(lab, mask, pal, "fs")
    assert out[2, 2] == -1
    assert set(np.unique(out[mask])) == {0, 1}  # grey becomes a black/white mix


def test_reproducible(photo):
    a = convert(png_bytes(photo), Params(width=70, max_colors=12))
    b = convert(png_bytes(photo), Params(width=70, max_colors=12))
    assert np.array_equal(a.grid, b.grid)
    assert [c.code for c in a.colors] == [c.code for c in b.colors]


def test_transparency_becomes_empty(logo):
    p = convert(png_bytes(logo), Params(width=30, max_colors=4, mode="drawing"))
    assert p.grid[0, 0] == -1 and p.grid[-1, -1] == -1
    assert p.grid[15, 15] >= 0
    # Drawing mode: anti-aliased edges must not eat palette slots.
    assert len(p.colors) == 2


def test_background_removal():
    im = Image.new("RGB", (200, 200), (250, 250, 245))
    im.paste((20, 60, 200), (60, 60, 140, 140))
    p = convert(png_bytes(im), Params(width=40, max_colors=4, remove_bg=True))
    assert p.grid[0, 0] == -1
    assert p.grid[20, 20] >= 0
    assert len(p.colors) == 1


def test_background_mask_only_connected():
    lab = rgb_to_lab(np.full((10, 10, 3), 255, np.uint8))
    lab[3:7, 3:7] = rgb_to_lab(np.array([0, 0, 0]))
    lab[4:6, 4:6] = rgb_to_lab(np.array([255, 255, 255]))  # white hole inside
    m = background_mask(lab, np.ones((10, 10), bool))
    assert m[0, 0] and not m[4, 4] and not m[3, 3]


def test_pixel_art_detection(pixel_art):
    assert detect_pixel_size(np.asarray(pixel_art)) == (10, 10)
    p = convert(png_bytes(pixel_art), Params(mode="pixel", max_colors=None))
    assert (p.width, p.height) == (16, 12)
    assert len(p.colors) == 5


def test_noise_cleanup():
    g = np.zeros((7, 7), np.int32)
    g[3, 3] = 1  # isolated cell
    g[0, 0] = -1  # empty stays empty
    out = remove_noise(g, 1)
    assert out[3, 3] == 0 and out[0, 0] == -1
    assert remove_noise(g, 0)[3, 3] == 1


def test_merge_rare():
    lab = rgb_to_lab(np.array([[0, 0, 0], [10, 10, 10], [255, 255, 255]]))
    g = np.array([[0] * 10 + [1] + [2] * 10])
    out = merge_rare(g, lab, 3)
    assert out[0, 10] == 0  # merged into the nearest kept colour (black)


def test_stats(photo):
    p = convert(png_bytes(photo), Params(width=70, max_colors=10, fabric_count=14))
    w_cm, _ = p.size_cm
    assert w_cm == pytest.approx(70 / 14 * 2.54, abs=0.05)
    assert all(c.skeins > 0 for c in p.colors)


def test_load_errors(tmp_path):
    with pytest.raises(ImageLoadError) as e:
        load_image(b"definitely not an image")
    assert e.value.code == "err_unreadable"
    with pytest.raises(ImageLoadError) as e:
        load_image(png_bytes(Image.new("RGB", (4, 4))))
    assert e.value.code == "err_too_small"
    path = tmp_path / "x.png"
    Image.new("RGB", (40, 30)).save(path)
    assert probe_image(path) == (40, 30, "PNG")


def test_gif_first_frame_and_big_input_shrunk():
    frames = [Image.new("RGB", (50, 50), c) for c in ((255, 0, 0), (0, 0, 255))]
    import io

    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:])
    rgb, _ = load_image(buf.getvalue())
    assert tuple(rgb[10, 10]) == (255, 0, 0)
    rgb, _ = load_image(png_bytes(Image.new("RGB", (3000, 200))), max_side=1000)
    assert max(rgb.shape[:2]) == 1000


def test_performance_big_photo():
    """4000x3000 -> 300 cells wide, 40 colours: must take 'a few seconds'."""
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:3000, 0:4000]
    arr = np.stack([xx / 4000 * 255, yy / 3000 * 255, 128 + 100 * np.sin(xx / 200)], -1)
    arr = np.clip(arr + rng.normal(0, 10, arr.shape), 0, 255).astype(np.uint8)
    data = png_bytes(Image.fromarray(arr), "JPEG")
    t = time.perf_counter()
    p = convert(data, Params(width=300, max_colors=40))
    elapsed = time.perf_counter() - t
    assert p.width == 300 and len(p.colors) <= 40
    assert elapsed < 10, elapsed
