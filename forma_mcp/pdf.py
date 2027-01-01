"""Writes a DXF sheet as a PDF of exactly the sheet's size. One paper millimetre is one PDF millimetre.

ezdxf's own PDF output needs PyMuPDF, which is AGPL and 64 MB. This needs nothing but ezdxf.
"""
from __future__ import annotations

import os
import zlib

POINTS = 72 / 25.4


def use_our_font() -> None:
    """Letters come from the font in this package, so a drawing is the same on every computer. One
    without fonts, such as a server or a container, would get an empty box for every number."""
    from ezdxf.fonts.fonts import font_manager
    if getattr(font_manager, "_garycad", False):
        return
    font_manager.clear()
    font_manager.scan_all([os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")])
    if not font_manager.has_font("DejaVuSans.ttf"):
        raise RuntimeError("the font for drawings is missing from forma_mcp/fonts; install GaryCAD again")
    font_manager._garycad = True


def write_pdf(dxf, pdf_path: str, width: float, height: float) -> None:
    """`dxf` is the path of a drawing, or one that ezdxf has open."""
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
    doc = ezdxf.readfile(dxf) if isinstance(dxf, str) else dxf
    sheet = _sheet_class()()
    Frontend(RenderContext(doc), sheet, config=Configuration(
        color_policy=ColorPolicy.BLACK, background_policy=BackgroundPolicy.WHITE)).draw_layout(doc.modelspace())
    with open(pdf_path, "wb") as stream:
        stream.write(_document("\n".join(sheet.marks).encode("ascii"), width, height))


def _document(marks: bytes, width: float, height: float) -> bytes:
    """A PDF with one page. Its marks are in millimetres; the first line of the page scales them."""
    drawing = zlib.compress(b"%.6f 0 0 %.6f 0 0 cm 1 j 1 J\n" % (POINTS, POINTS) + marks, 9)
    return bound([(drawing, width * POINTS, height * POINTS)])


def bound(pages: list[tuple[bytes, float, float]]) -> bytes:
    """A PDF of these pages: the packed marks of each, and its size in points."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (3 + 2 * i) for i in range(len(pages))), len(pages))]
    for drawing, width, height in pages:
        objects += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.4f %.4f] /Contents %d 0 R /Resources << >> >>" % (width, height, len(objects) + 2),
                    b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(drawing) + drawing + b"\nendstream"]
    out, starts = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for number, body in enumerate(objects, 1):
        starts.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % at for at in starts)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, table))


def _sheet_class():
    from ezdxf.addons.drawing.backend import Backend
    from ezdxf.path import Command

    def at(point) -> str:
        return f"{point.x:.4f} {point.y:.4f}"

    def outline(path) -> str:
        words, here = [f"{at(path.start)} m"], path.start
        for step in path.commands():
            if step.type == Command.MOVE_TO:
                words.append(f"{at(step.end)} m")
            elif step.type == Command.LINE_TO:
                words.append(f"{at(step.end)} l")
            elif step.type == Command.CURVE3_TO:         # PDF has cubic curves only
                one, two = here + (step.ctrl - here) * (2 / 3), step.end + (step.ctrl - step.end) * (2 / 3)
                words.append(f"{at(one)} {at(two)} {at(step.end)} c")
            else:
                words.append(f"{at(step.ctrl1)} {at(step.ctrl2)} {at(step.end)} c")
            here = step.end
        return " ".join(words)

    class Sheet(Backend):
        def __init__(self):
            super().__init__()
            self.marks: list[str] = []

        def _pen(self, properties) -> str:
            red, green, blue = (value / 255 for value in properties.rgb)
            return f"{red:.3f} {green:.3f} {blue:.3f} RG {red:.3f} {green:.3f} {blue:.3f} rg {max(properties.lineweight, 0.05):.3f} w"

        def draw_point(self, pos, properties) -> None:
            self.draw_line(pos, pos, properties)          # round ends make it a dot

        def draw_line(self, start, end, properties) -> None:
            self.draw_solid_lines([(start, end)], properties)

        def draw_solid_lines(self, lines, properties) -> None:
            drawn = " ".join(f"{at(a)} m {at(b)} l" for a, b in lines)
            if drawn:
                self.marks.append(f"{self._pen(properties)} {drawn} S")

        def draw_path(self, path, properties) -> None:
            if len(path):
                self.marks.append(f"{self._pen(properties)} {outline(path)} S")

        def draw_filled_paths(self, paths, properties) -> None:
            drawn = " ".join(outline(path) + " h" for path in paths if len(path))
            if drawn:
                self.marks.append(f"{self._pen(properties)} {drawn} f*")

        def draw_filled_polygon(self, points, properties) -> None:
            corners = points.vertices()
            if len(corners) > 2:
                self.marks.append(f"{self._pen(properties)} {at(corners[0])} m " + " ".join(f"{at(p)} l" for p in corners[1:]) + " h f")

        def draw_image(self, image_data, properties) -> None:
            raise ValueError("a drawing with a picture in it cannot be written as PDF; use the DXF")

        def set_background(self, color) -> None:
            pass                                          # paper is white

        def clear(self) -> None:
            self.marks.clear()

    return Sheet
