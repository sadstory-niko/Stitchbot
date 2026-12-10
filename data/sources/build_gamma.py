"""Rebuild data/gamma_colors.json from gamma_freehandmade.txt.

Usage (from the project root):
    python data/sources/build_gamma.py

gamma_freehandmade.txt is the "Gamma -> DMC" table of
https://freehandmade.com/dmc-gamma-embroidery-floss-conversion-chart/ (retrieved 2026-12-01),
one line per Gamma thread: ``code;RRGGBB;Russian name;analogs``. Each analog is a DMC number
followed by the page's match mark: ``=`` (+, close), ``~`` (+-, similar), ``?`` (!, differs),
``x`` (-, no substitute).
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent
MATCH = {"=": "close", "~": "similar", "?": "different", "x": "none"}

SOURCE = {
    "name": "freehandmade.com: DMC to Gamma Floss Conversion Chart (with Color Names), "
    "table Gamma -> DMC",
    "url": "https://freehandmade.com/dmc-gamma-embroidery-floss-conversion-chart/",
    "retrieved": "2026-12-01",
    "notes": "Codes, Russian names and swatch colours as published on the page (screen colours, "
    "approximate, not measured on real skeins). dmc_analogs and their match quality are the "
    "page's own comparison of real thread samples. The source has no English names, so name_en "
    "shows the closest DMC number. Cross-checked against the DMC-Gamma table on mirponitke.ru.",
}


def parse_line(line: str, dmc_codes: set[str]) -> dict:
    code, hx, name, raw_analogs = line.rstrip("\n").split(";")
    analogs: list[dict] = []
    for a in raw_analogs.split(","):
        num, mark = a[:-1], a[-1]
        if num == "-" or any(x["dmc"] == num for x in analogs):
            continue
        analogs.append({"dmc": num, "match": MATCH[mark], "in_palette": num in dmc_codes})
    best = next((a["dmc"] for a in analogs if a["match"] in ("close", "similar")), None)
    return {
        "code": code,
        "name_en": f"≈ DMC {best}" if best else f"Gamma {code}",
        "name_ru": name,
        "hex": "#" + hx.upper(),
        "dmc_analogs": analogs,
    }


def main() -> None:
    dmc = json.loads((DATA / "dmc_colors.json").read_text(encoding="utf-8"))
    dmc_codes = {c["code"] for c in dmc["colors"]}
    lines = (HERE / "gamma_freehandmade.txt").read_text(encoding="utf-8").splitlines()
    colors = [parse_line(line, dmc_codes) for line in lines if line.strip()]
    doc = {
        "format_version": 1,
        "brand": "Gamma",
        "product": "Гамма, мулине (хлопок 100%, моток 8 м)",
        "source": SOURCE,
        "colors": colors,
    }
    out = DATA / "gamma_colors.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(colors)} colours -> {out}")


if __name__ == "__main__":
    main()
