import json

import pytest

from converter.palette import (
    DATA_DIR,
    DEFAULT_PALETTE_PATH,
    PaletteError,
    brand_name,
    get_palette,
    load_palette,
    validate_palette_dict,
)
from converter.symbols import assign_symbols, symbol_set


def test_bundled_palette_is_valid():
    data = json.loads(DEFAULT_PALETTE_PATH.read_text(encoding="utf-8"))
    assert validate_palette_dict(data) == []
    pal = load_palette()
    assert len(pal) == 489
    codes = [t.code for t in pal.threads]
    assert len(set(codes)) == len(codes)
    for special in ("310", "B5200", "BLANC", "ECRU"):
        assert special in codes


def test_known_colours():
    pal = load_palette()
    assert pal.threads[pal.find("310")].hex == "#000000"
    assert pal.threads[pal.find("b5200")].hex == "#FFFFFF"
    assert pal.find("ecru") is not None
    assert pal.find("99999") is None


def test_validation_catches_problems(tmp_path):
    bad = {
        "format_version": 1,
        "colors": [
            {"code": "310", "name_en": "Black", "hex": "#000000"},
            {"code": "310", "name_en": "Dup", "hex": "#000000"},
            {"code": "X1", "name_en": "Bad code", "hex": "#zzzzzz"},
        ],
    }
    errors = validate_palette_dict(bad)
    assert any("duplicate" in e for e in errors)
    assert any("bad code" in e for e in errors)
    assert any("bad hex" in e for e in errors)
    p = tmp_path / "p.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(PaletteError):
        load_palette(p)


def test_symbols():
    syms = symbol_set()
    assert len(syms) >= 120
    assert len(set(syms)) == len(syms)
    for confusable in "O0Il1":
        assert confusable not in syms
    many = assign_symbols(489)
    assert len(set(many)) == 489
    every_gamma = assign_symbols(598)
    assert len(set(every_gamma)) == 598
    assert every_gamma[:489] == many  # adding Gamma did not change DMC symbols


def test_bundled_gamma_palette():
    data = json.loads((DATA_DIR / "gamma_colors.json").read_text(encoding="utf-8"))
    assert validate_palette_dict(data) == []
    assert data["brand"] == "Gamma" and data["source"]["url"].startswith("https://")
    pal = get_palette("gamma")
    assert len(pal) == 598 and pal.brand == "Gamma"
    codes = [t.code for t in pal.threads]
    assert all(len(c) == 4 and c.isdigit() for c in codes)
    assert len(set(codes)) == len(codes)
    black = pal.threads[pal.find("0420")]
    assert black.hex == "#000000" and black.dmc == "310" and black.name("ru") == "Черный"
    assert pal.find("1") == pal.find("0001")  # leading zeros optional
    assert pal.threads[pal.find("0006")].dmc is None  # no DMC analog in the source
    # DMC analogs point to real DMC numbers (3885, 3889, 3893 are newer than our DMC file).
    dmc_codes = {t.code for t in get_palette("dmc").threads}
    analogs = {a["dmc"] for c in data["colors"] for a in c["dmc_analogs"]}
    assert analogs - dmc_codes <= {"3885", "3889", "3893"}


def test_palette_registry():
    assert brand_name("gamma") == "Gamma" and brand_name(None) == "DMC"
    assert get_palette("GAMMA") is get_palette("gamma")
    assert get_palette("nope") is get_palette("dmc")
    assert len(get_palette()) == 489
