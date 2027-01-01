"""Where the views stand: unfolded in the third angle, at the largest scale at which every view, with the sizes and
notes beside it, has room and nothing covers the title block."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .sheet import BLOCK_H, BLOCK_W, BORDER

# The side views unfold around the front; the back follows the right side.
_GRID = {"left": (0, 1), "front": (1, 1), "right": (2, 1), "back": (3, 1), "top": (1, 0), "bottom": (1, 2), "iso": (2, 0), "section": (3, 0)}
SCALES = (10, 5, 2, 1, 1 / 2, 1 / 4, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100, 1 / 200, 1 / 500, 1 / 1000)
MARGIN, GAP, LOOSE = 6.0, 8.0, 30.0      # mm: to the border, between views at the least, and at the most


@dataclass
class ViewPlacement:
    name: str
    center_x: float
    center_y: float
    scale: float
    block: object = None


def ratio(scale: float) -> str:
    return f"{scale:g}:1" if scale >= 1 else f"1:{1 / scale:g}"


def arrange(views: dict, blocks, width: float, height: float, notes: tuple[float, float] = (0.0, 0.0)) -> list[ViewPlacement]:
    """`blocks(name, scale, scale of the sheet)` gives the room of a view. `notes` is the room of the general notes in the
    lower left corner. Raises ValueError when no scale fits."""
    for name, view in views.items():
        x0, y0, x1, y1 = view.bbox_2d
        if name not in _GRID:
            raise ValueError(f"Unknown drawing view: {name}")
        if not all(map(math.isfinite, view.bbox_2d)) or x1 <= x0 or y1 <= y0:
            raise ValueError(f"{name} needs a finite, non-empty projected extent")
    taken = [(width - BORDER - BLOCK_W, BORDER, width - BORDER, BORDER + BLOCK_H)]
    if all(notes):
        taken.append((BORDER, BORDER, BORDER + 4 + notes[0], BORDER + 4 + notes[1]))
    for scale in SCALES if views else ():
        for picture in (1, 1 / 2) if "iso" in views and len(views) > 1 else (1,):
            made = {name: blocks(name, scale * (picture if name == "iso" else 1), scale) for name in views}
            found = _place(made, width, height, taken)
            if found:
                return [ViewPlacement(name, *found[name], scale * (picture if name == "iso" else 1), made[name]) for name in views]
    if views:
        raise ValueError("No standard scale fits the requested views on this sheet")
    return []


def _place(made: dict, width: float, height: float, taken) -> dict | None:
    columns, rows = sorted({_GRID[name][0] for name in made}), sorted({_GRID[name][1] for name in made})
    left = {c: max(b.left for n, b in made.items() if _GRID[n][0] == c) for c in columns}
    right = {c: max(b.right for n, b in made.items() if _GRID[n][0] == c) for c in columns}
    above = {r: max(b.above for n, b in made.items() if _GRID[n][1] == r) for r in rows}
    below = {r: max(b.below for n, b in made.items() if _GRID[n][1] == r) for r in rows}
    wide, tall = sum(left.values()) + sum(right.values()), sum(above.values()) + sum(below.values())
    free_w, free_h = width - 2 * (BORDER + MARGIN) - wide, height - 2 * (BORDER + MARGIN) - tall
    if free_w < GAP * (len(columns) - 1) or free_h < GAP * (len(rows) - 1):
        return None
    for tight in (False, True):                          # loosely when that goes, else close together
        gap_w = GAP if tight else min(LOOSE, free_w / (len(columns) + 1)) if len(columns) > 1 else 0
        gap_h = GAP if tight else min(LOOSE, free_h / (len(rows) + 1)) if len(rows) > 1 else 0
        rest_w, rest_h = free_w - gap_w * (len(columns) - 1), free_h - gap_h * (len(rows) - 1)
        if rest_w < 0 or rest_h < 0:
            continue
        for down in (0.5, 0.25, 0.0):
            for over in (0.5, 0.25, 0.0):
                x, y, xs, ys = BORDER + MARGIN + rest_w * over, height - BORDER - MARGIN - rest_h * down, {}, {}
                for c in columns:
                    xs[c] = x + left[c]
                    x += left[c] + right[c] + gap_w
                for r in rows:
                    ys[r] = y - above[r]
                    y -= above[r] + below[r] + gap_h
                spots = {name: (xs[_GRID[name][0]], ys[_GRID[name][1]]) for name in made}
                if not any(spots[n][0] - b.left < box[2] + 2 and spots[n][0] + b.right > box[0] - 2 and spots[n][1] - b.below < box[3] + 2
                           and spots[n][1] + b.above > box[1] - 2 for n, b in made.items() for box in taken):
                    return spots
    return None
