"""The picture of a drawing, made from its PDF without another program.

GaryCAD writes its PDFs itself (forma_mcp/pdf.py): one page, lines and filled outlines in millimetres, letters as
outlines. This reads those few marks back and paints them, so the picture is the page that gets printed. A PDF by
anyone else is refused.
"""
from __future__ import annotations

import re
import zlib

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from .errors import InputError

FINER = 3                # painted this much larger, then made smaller, for smooth edges
_PAGE = re.compile(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]")
_MARKS = re.compile(rb"/Length (\d+) /Filter /FlateDecode >>\nstream\n")


def page(pdf_path: str) -> tuple[bytes, float, float]:
    """(the packed marks, the width and the height in points) of the first page."""
    with open(pdf_path, "rb") as f:
        data = f.read()
    size, marks = _PAGE.search(data), _MARKS.search(data)
    if not size or not marks:
        raise InputError("this PDF was not made by GaryCAD, so GaryCAD has no picture of it")
    return data[marks.end():marks.end() + int(marks.group(1))], *(float(value) for value in size.groups())


def draw(pdf_path: str, png_path: str, dpi: int = 150) -> None:
    packed, width, height = page(pdf_path)
    try:
        head, _, body = zlib.decompress(packed).decode("ascii").partition("\n")
        if not head.endswith(" 0 0 cm 1 j 1 J"):
            raise ValueError("another program's page")
    except (ValueError, zlib.error):
        raise InputError("this PDF was not made by GaryCAD, so GaryCAD has no picture of it") from None
    size = round(width / 72 * dpi), round(height / 72 * dpi)
    _paint(body, size, dpi / 25.4 * FINER).reduce(FINER).save(png_path, "PNG", dpi=(dpi, dpi))


def _paint(body: str, size, scale: float) -> Image.Image:
    ink = Image.new("L", (size[0] * FINER, size[1] * FINER), 255)
    brush, tall = ImageDraw.Draw(ink), size[1] * FINER
    numbers, runs, tone, wide = [], [], 0, 1

    def corner() -> np.ndarray:
        x, y = numbers[-2:]
        return np.array([x * scale, tall - y * scale])

    for word in body.split():
        if word == "m":
            runs.append([corner()])
        elif word == "l":
            runs[-1].append(corner())
        elif word == "c":
            here = runs[-1][-1]
            one, two, end = (np.array([x * scale, tall - y * scale]) for x, y in zip(numbers[-6::2], numbers[-5::2]))
            t = np.linspace(0, 1, 2 + int(np.hypot(*(end - here)) ** 0.5))[1:, None]
            back = 1 - t
            runs[-1].extend(back ** 3 * here + 3 * back ** 2 * t * one + 3 * back * t ** 2 * two + t ** 3 * end)
        elif word == "rg":
            tone = round(255 * (0.299 * numbers[-3] + 0.587 * numbers[-2] + 0.114 * numbers[-1]))
        elif word == "w":
            wide = max(numbers[-1] * scale, 1)
        elif word == "S":
            for run in runs:
                _line(brush, run, tone, wide)
            runs = []
        elif word in ("f", "f*"):
            _fill(ink, runs, tone)
            runs = []
        elif word not in ("h", "RG"):
            numbers.append(float(word))
            continue
        numbers.clear()
    return ink


def _line(brush, run, tone: int, wide: float) -> None:
    points, half = [tuple(point) for point in run], wide / 2
    if wide >= 2:                    # round ends and corners, as in the PDF
        for x, y in points:
            brush.ellipse((x - half, y - half, x + half, y + half), fill=tone)
    if len(points) > 1:
        brush.line(points, fill=tone, width=round(wide))


def _fill(ink, runs, tone: int) -> None:
    """Outlines inside outlines are holes, as in the letter o."""
    runs = [np.array(run) for run in runs if len(run) > 2]
    if not runs:
        return
    everything = np.concatenate(runs)
    low, high = np.floor(everything.min(axis=0)).astype(int) - 1, np.ceil(everything.max(axis=0)).astype(int) + 2
    inside = Image.new("1", tuple(int(n) for n in high - low))
    for run in runs:
        one = Image.new("1", inside.size)
        ImageDraw.Draw(one).polygon([tuple(point) for point in run - low], fill=1)
        inside = ImageChops.logical_xor(inside, one)
    ink.paste(tone, tuple(int(n) for n in low), inside)
