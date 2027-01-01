"""A drawing sheet in paper millimetres: its layers, border, title block and marks, and the files it is saved as.

Dimensions are true DIMENSION entities, so another CAD program can edit them. Their lines and text are laid down here and
not by a library, so that a text stands exactly where the plan put it.
"""
from __future__ import annotations

import math
import os

import ezdxf
from ezdxf.enums import TextEntityAlignment as Align

SIZES = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0), "A0": (1189.0, 841.0)}
BORDER = 10.0
BLOCK_W, BLOCK_H = 180.0, 40.0           # the title block
TEXT = 2.5                               # mm, the height of a capital
LINE = 4.2                               # mm, from one line of a note to the next
ARROW = 2.5
_FONT = "DejaVuSans.ttf"
# name: (colour, line width in 1/100 mm, dashes in mm)
_LAYERS = {"OUTLINE": (7, 50, None), "HIDDEN": (8, 25, (3.0, 1.0)), "CENTER": (1, 18, (6.0, 1.2, 1.2, 1.2)), "TANGENT": (8, 13, None),
           "DIMENSION": (5, 18, None), "HATCH": (8, 13, None), "SECTION": (1, 50, (6.0, 1.5, 1.5, 1.5)), "TITLEBLOCK": (7, 50, None),
           "TEXT": (7, 25, None)}


def _font():
    from ezdxf.fonts.fonts import make_font

    from forma_mcp.pdf import use_our_font
    use_our_font()
    return make_font(_FONT, cap_height=1.0)


def width_of(text: str, height: float = TEXT) -> float:
    if not hasattr(width_of, "font"):
        width_of.font = _font()
    return width_of.font.text_width(text.replace("%%c", "Ø").replace("%%d", "°")) * height


class Sheet:
    def __init__(self, size: str = "A3"):
        self.width, self.height = SIZES[size]
        self.size = size
        width_of("")                     # the font is there from now on
        self.doc = ezdxf.new("R2013")
        self.doc.units = ezdxf.units.MM
        self.doc.styles.new("GaryCAD", dxfattribs={"font": _FONT})
        for name, (color, weight, dashes) in _LAYERS.items():
            layer = self.doc.layers.add(name, color=color, lineweight=weight)
            if dashes:
                pattern = [length if i % 2 == 0 else -length for i, length in enumerate(dashes)]
                self.doc.linetypes.add(f"GARYCAD_{name}", [sum(dashes), *pattern], description=name.lower())
                layer.dxf.linetype = f"GARYCAD_{name}"
        for name in ("GaryCAD", "3D3D"):   # the second for annotation files, which name it
            style = self.doc.dimstyles.new(name).dxf
            style.dimtxsty, style.dimtxt, style.dimasz = "GaryCAD", TEXT, ARROW
            style.dimexe, style.dimexo, style.dimgap, style.dimtad = 1.5, 1.0, 0.8, 0
            style.dimtih = style.dimtoh = 1 if name == "GaryCAD" else 0
            style.dimdec, style.dimzin, style.dimdsep = 2, 8, ord(".")
            style.dimlwd = style.dimlwe = -1          # as wide as their layer says
        self.space = self.doc.modelspace()
        self.into = self.space
        self.words: list[tuple[str, tuple[float, float, float, float]]] = []       # every text and the room it takes

    # -- marks ----------------------------------------------------------------
    def line(self, a, b, layer: str) -> None:
        if math.dist(a, b) > 1e-6:
            self.into.add_line(tuple(map(float, a)), tuple(map(float, b)), dxfattribs={"layer": layer})

    def text(self, at, text: str, height: float = TEXT, align: str = "left", layer: str = "TEXT", *, room: float | None = None, turned=False) -> None:
        """One line. `at` is the middle of its height; `room` makes it smaller, then shorter, until it fits."""
        width = width_of(text, height)
        if room and width > room:
            height = max(height * room / width, 1.6)
            while len(text) > 1 and width_of(text, height) > room + 1e-6:
                text = text.rstrip("…")[:-1] + "…"
            width = width_of(text, height)
        way = {"left": Align.MIDDLE_LEFT, "center": Align.MIDDLE_CENTER, "right": Align.MIDDLE_RIGHT}[align]
        entity = self.into.add_text(text, height=height, rotation=90 if turned else 0, dxfattribs={"layer": layer, "style": "GaryCAD"})
        entity.set_placement(tuple(map(float, at)), align=way)
        before = {"left": 0.0, "center": width / 2, "right": width}[align]
        x, y = at
        box = (x - height / 2, y - before, x + height / 2, y - before + width) if turned else (x - before, y - height / 2, x - before + width, y + height / 2)
        self.words.append((text, box))

    def arrow(self, tip, way) -> None:
        """A filled head at `tip`, pointing along the unit vector `way`."""
        (x, y), (dx, dy) = tip, way
        back, side = ARROW, ARROW / 6
        self.into.add_solid([(x, y), (x - back * dx - side * dy, y - back * dy + side * dx), (x - back * dx + side * dy, y - back * dy - side * dx)],
                            dxfattribs={"layer": "DIMENSION"})

    # -- dimensions -----------------------------------------------------------
    def dimension(self, a, b, across: float, upright: bool, text: str, at=None) -> None:
        """The distance from a to b along the paper: sideways, or up when `upright`. `across` is where the line stands. Without
        `at` the text stands in the middle of the line; with it the arrows come from outside and a line runs to the text."""
        def place(along, over):
            return (over, along) if upright else (along, over)
        i = 1 if upright else 0
        (low, start), (high, end) = sorted([(a[i], a[1 - i]), (b[i], b[1 - i])])
        with _Dimension(self, 0, text, defpoint=place(high, across), defpoint2=a, defpoint3=b, angle=90 if upright else 0,
                        text_midpoint=at or place((low + high) / 2, across)):
            for along, over in ((low, start), (high, end)):
                out = math.copysign(1.0, across - over)
                self.line(place(along, over + out), place(along, across + 1.5 * out), "DIMENSION")
            if at is None:
                half = (TEXT if upright else width_of(text)) / 2 + 1.0
                self.line(place(low, across), place((low + high) / 2 - half, across), "DIMENSION")
                self.line(place((low + high) / 2 + half, across), place(high, across), "DIMENSION")
                self.arrow(place(low, across), place(-1, 0))
                self.arrow(place(high, across), place(1, 0))
                self.text(place((low + high) / 2, across), text, align="center", layer="DIMENSION")
            else:
                half = (TEXT if upright else width_of(text)) / 2 + 1.0
                self.line(place(min(low - 2 * ARROW, at[i] + half if at[i] < low else low), across), place(low, across), "DIMENSION")
                self.line(place(high, across), place(max(high + 2 * ARROW, at[i] - half if at[i] > high else high), across), "DIMENSION")
                self.line(place(low, across), place(high, across), "DIMENSION")
                self.arrow(place(low, across), place(1, 0))
                self.arrow(place(high, across), place(-1, 0))
                self.text(at, text, align="center", layer="DIMENSION")

    def ordinate(self, feature, knee: float, end, upright: bool, text: str) -> None:
        """How far a place is from the zero edge, at the end of a line from it. With `upright` the place is a height."""
        i = 1 if upright else 0

        def place(along, over):
            return (over, along) if upright else (along, over)
        with _Dimension(self, 6 if upright else 6 | 64, text, defpoint=(0, 0), defpoint2=feature, defpoint3=end, text_midpoint=end):
            out = math.copysign(1.0, end[1 - i] - feature[1 - i])
            points = [place(feature[i], feature[1 - i] + out), place(feature[i], knee), place(end[i], knee + 3 * out), end]
            for a, b in zip(points, points[1:]):
                self.line(a, b, "DIMENSION")
            self.text(place(end[i], end[1 - i] + out), text, align="left" if out > 0 else "right", layer="DIMENSION", turned=not upright)

    def note(self, tip, elbow, start, lines: list[str]) -> None:
        """Lines of text with an arrow to what they are about. `start` is the end of the arrow's line, beside the text."""
        self.space.add_leader([tuple(map(float, point)) for point in (tip, elbow, start)], dimstyle="GaryCAD",
                              dxfattribs={"layer": "DIMENSION"})
        leftward = start[0] < elbow[0]
        for i, line in enumerate(lines):
            self.text((start[0] + (-1.0 if leftward else 1.0), start[1] - i * LINE), line, align="right" if leftward else "left", layer="DIMENSION")

    # -- the sheet itself -----------------------------------------------------
    def frame(self, *, title: str, number: str, material: str, scale: str, date: str, by: str, tolerance: str, revision: str, job: str = "", page: str = "") -> None:
        left, bottom, right, top = BORDER, BORDER, self.width - BORDER, self.height - BORDER
        self.space.add_lwpolyline([(left, bottom), (right, bottom), (right, top), (left, top)], close=True, dxfattribs={"layer": "TITLEBLOCK"})
        x, y = right - BLOCK_W, bottom
        self.line((x, y), (x, y + BLOCK_H), "TITLEBLOCK")
        self.line((x, y + BLOCK_H), (right, y + BLOCK_H), "TITLEBLOCK")

        def cell(x0, y0, w, h, caption, text, height=2.8) -> None:
            for a, b in (((x0, y0), (x0 + w, y0)), ((x0 + w, y0), (x0 + w, y0 + h))):
                self.line(a, b, "DIMENSION")
            self.text((x0 + 1.5, y0 + h - 2.4), caption, 1.6)
            self.text((x0 + 1.5, y0 + (h - 3.2) / 2), text, height, room=w - 3)
        cell(x, y + 24, 60, 16, "DRAWN BY", by, 4.0)
        cell(x + 60, y + 24, 120, 16, "TITLE", title, 5.0)
        cell(x, y + 12, 60, 12, "MATERIAL", material)
        cell(x + 60, y + 12, 60, 12, "DRAWING", number)
        cell(x + 120, y + 12, 20, 12, "REV", revision)
        cell(x + 140, y + 12, 40, 12, "JOB" if job else "SHEET", job or f"{page} {self.size}".strip())
        cell(x, y, 60, 12, "SIZES IN MM. TOLERANCE", tolerance)
        cell(x + 60, y, 30, 12, "SCALE", scale)
        cell(x + 90, y, 40, 12, "DATE", date)
        self._third_angle(x + 155, y + 6)

    def _third_angle(self, x: float, y: float) -> None:
        """The sign for how the views are unfolded: a cone from its small end, then from its side."""
        for radius in (1.6, 3.2):
            self.space.add_circle((x - 7, y), radius, dxfattribs={"layer": "DIMENSION"})
        corners = [(x + 1, y - 1.6), (x + 9, y - 3.2), (x + 9, y + 3.2), (x + 1, y + 1.6)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            self.line(a, b, "DIMENSION")
        for a, b in (((x - 11.5, y), (x - 2.5, y)), ((x - 7, y - 4.5), (x - 7, y + 4.5)), ((x - 0.5, y), (x + 10.5, y))):
            self.line(a, b, "CENTER")

    def wrapped(self, notes: list[str]) -> list[str]:
        """The general notes in lines that fit beside the title block."""
        room, lines = self.width - 2 * BORDER - BLOCK_W - 8, []
        for note in notes:
            lines.append("")
            for word in note.split():
                longer = f"{lines[-1]} {word}".strip()
                if width_of(longer) <= room or not lines[-1]:
                    lines[-1] = longer
                else:
                    lines.append(word)
        return lines

    def general_notes(self, lines: list[str]) -> None:
        for i, line in enumerate(reversed(lines)):
            self.text((BORDER + 4, BORDER + 4 + i * LINE), line)

    # -- files ----------------------------------------------------------------
    def save(self, path: str) -> None:
        """The DXF, or the PDF or SVG when the path ends so. It appears whole: someone may be reading the last one."""
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        waiting = f"{path}.{os.getpid()}"
        self._write(waiting, os.path.splitext(path)[1].lower())
        os.replace(waiting, path)

    def _write(self, path: str, kind: str) -> None:
        if kind == ".pdf":
            from forma_mcp.pdf import write_pdf
            write_pdf(self.doc, path, self.width, self.height)
        elif kind == ".svg":
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._svg())
        else:
            self.doc.saveas(path)

    def _svg(self) -> str:
        from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg
        from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
        from ezdxf.math import BoundingBox2d
        backend = svg.SVGBackend()
        Frontend(RenderContext(self.doc), backend, config=Configuration(
            color_policy=ColorPolicy.BLACK, background_policy=BackgroundPolicy.WHITE)).draw_layout(self.space)
        return backend.get_string(layout.Page(self.width, self.height), settings=layout.Settings(fit_page=False, scale=1),
                                  render_box=BoundingBox2d([(0, 0), (self.width, self.height)]))


class _Dimension:
    """A DIMENSION entity whose picture is whatever is drawn inside the `with`."""
    def __init__(self, sheet: Sheet, kind: int, text: str, **points):
        self.sheet, self.block = sheet, sheet.doc.blocks.new_anonymous_block(type_char="D")
        points = {key: tuple(map(float, value)) if isinstance(value, tuple) else float(value) for key, value in points.items()}
        sheet.space.new_entity("DIMENSION", {"dimtype": kind | 32 | 128, "text": text, "dimstyle": "GaryCAD", "layer": "DIMENSION",
                                             "geometry": self.block.name, **points})

    def __enter__(self):
        self.sheet.into = self.block

    def __exit__(self, *_):
        self.sheet.into = self.sheet.space
