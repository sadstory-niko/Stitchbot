import numpy as np
import pytest

from converter.color import ciede2000, lab_to_rgb, nearest_ciede2000, rgb_to_lab

# Pairs from Sharma, Wu, Dalal (2005), "The CIEDE2000 Color-Difference Formula:
# Implementation Notes, Supplementary Test Data, and Mathematical Observations".
SHARMA = [
    ((50.0000, 2.6772, -79.7751), (50.0000, 0.0000, -82.7485), 2.0425),
    ((50.0000, 3.1571, -77.2803), (50.0000, 0.0000, -82.7485), 2.8615),
    ((50.0000, 2.8361, -74.0200), (50.0000, 0.0000, -82.7485), 3.4412),
    ((50.0000, -1.3802, -84.2814), (50.0000, 0.0000, -82.7485), 1.0000),
    ((50.0000, 0.0000, 0.0000), (50.0000, -1.0000, 2.0000), 2.3669),
    ((50.0000, 2.4900, -0.0010), (50.0000, -2.4900, 0.0009), 7.1792),
    ((50.0000, 2.5000, 0.0000), (73.0000, 25.0000, -18.0000), 27.1492),
    ((50.0000, 2.5000, 0.0000), (61.0000, -5.0000, 29.0000), 22.8977),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((63.0109, -31.0961, -5.8663), (62.8187, -29.7946, -4.0864), 1.2630),
    ((22.7233, 20.0904, -46.6940), (23.0331, 14.9730, -42.5619), 2.0373),
    ((90.8027, -2.0831, 1.4410), (91.1528, -1.6435, 0.0447), 1.4441),
]


@pytest.mark.parametrize(("lab1", "lab2", "expected"), SHARMA)
def test_ciede2000_reference(lab1, lab2, expected):
    assert ciede2000(np.array(lab1), np.array(lab2)) == pytest.approx(expected, abs=1e-4)


def test_ciede2000_symmetric_and_zero():
    rng = np.random.default_rng(0)
    a = rng.uniform([0, -100, -100], [100, 100, 100], (200, 3))
    b = rng.uniform([0, -100, -100], [100, 100, 100], (200, 3))
    np.testing.assert_allclose(ciede2000(a, b), ciede2000(b, a), atol=1e-9)
    np.testing.assert_allclose(ciede2000(a, a), 0, atol=1e-9)


def test_lab_known_values():
    lab = rgb_to_lab(np.array([[255, 255, 255], [0, 0, 0], [255, 0, 0]]))
    np.testing.assert_allclose(lab[0], [100, 0, 0], atol=0.01)
    np.testing.assert_allclose(lab[1], [0, 0, 0], atol=0.01)
    np.testing.assert_allclose(lab[2], [53.24, 80.09, 67.20], atol=0.05)


def test_lab_roundtrip():
    rgb = np.random.default_rng(1).integers(0, 256, (500, 3)).astype(np.uint8)
    back = lab_to_rgb(rgb_to_lab(rgb))
    assert np.abs(back.astype(int) - rgb).max() <= 1


def test_matches_scikit_image():
    skc = pytest.importorskip("skimage.color")
    rng = np.random.default_rng(2)
    rgb = rng.integers(0, 256, (300, 3)).astype(np.uint8)
    ours = rgb_to_lab(rgb)
    theirs = skc.rgb2lab(rgb[None].astype(np.float64) / 255)[0]
    np.testing.assert_allclose(ours, theirs, atol=0.05)
    other = rgb_to_lab(rng.integers(0, 256, (300, 3)))
    np.testing.assert_allclose(ciede2000(ours, other), skc.deltaE_ciede2000(ours, other), atol=1e-6)


def test_nearest_matches_brute_force_on_dmc():
    from converter import default_palette

    pal = default_palette().lab
    pts = rgb_to_lab(np.random.default_rng(3).integers(0, 256, (3000, 3)))
    brute = ciede2000(pts[:, None, :], pal[None, :, :]).argmin(1)
    fast = nearest_ciede2000(pts, pal)
    # Same answer, or an exact tie in distance.
    np.testing.assert_allclose(ciede2000(pts, pal[fast]), ciede2000(pts, pal[brute]), atol=1e-9)


def test_nearest_small_palette_is_exhaustive():
    rng = np.random.default_rng(4)
    pal = rgb_to_lab(rng.integers(0, 256, (30, 3)))
    pts = rgb_to_lab(rng.integers(0, 256, (500, 3)))
    brute = ciede2000(pts[:, None, :], pal[None, :, :]).argmin(1)
    assert np.array_equal(nearest_ciede2000(pts, pal), brute)
