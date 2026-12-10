"""Versioned project file (.json): reopen a pattern later or import it elsewhere."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np

from converter.params import Params
from converter.pipeline import Pattern, PatternColor
from converter.stats import skeins

FORMAT_VERSION = 1


def to_project_dict(p: Pattern) -> dict:
    """Schema (format_version 1):

    width, height: grid size in cells
    params: conversion parameters
    brand: thread brand of the codes ("DMC" or "Gamma"; params.palette holds the id)
    palette: [{code, name_en, name_ru, hex, symbol, count, dmc?}] - index = colour id
             (dmc = closest DMC number, only for non-DMC threads)
    cells: list of rows, each a list of colour ids; -1 = empty cell
    """
    return {
        "format_version": FORMAT_VERSION,
        "generator": "stitchbot",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "width": p.width,
        "height": p.height,
        "params": p.params.to_dict(),
        "brand": p.brand,
        "palette": [
            {
                "code": c.code,
                "name_en": c.name_en,
                "name_ru": c.name_ru,
                "hex": c.hex,
                "symbol": c.symbol,
                "count": c.count,
                **({"dmc": c.dmc} if c.dmc else {}),
            }
            for c in p.colors
        ],
        "cells": p.grid.astype(int).tolist(),
    }


def to_project_json(p: Pattern) -> bytes:
    return json.dumps(to_project_dict(p), ensure_ascii=False, separators=(",", ":")).encode()


def from_project_dict(d: dict) -> Pattern:
    if d.get("format_version") != FORMAT_VERSION:
        raise ValueError(f"unsupported format_version {d.get('format_version')}")
    params = Params.from_dict(d.get("params"))

    colors = []
    for c in d["palette"]:
        h = c["hex"].lstrip("#")
        rgb = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        colors.append(
            PatternColor(
                c["code"],
                c["name_en"],
                c.get("name_ru"),
                c["hex"],
                rgb,
                c["symbol"],
                int(c["count"]),
                round(skeins(int(c["count"]), params.fabric_count, params.strands), 2),
                c.get("dmc"),
            )
        )
    grid = np.array(d["cells"], dtype=np.int16)
    if grid.shape != (d["height"], d["width"]):
        raise ValueError("cells do not match width/height")
    return Pattern(grid=grid, colors=colors, params=params)
