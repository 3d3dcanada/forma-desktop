"""Letters of solid material, in a line or several: standing up from a face, or sunk into it.

The typefaces come with GaryCAD. A typeface that is only on one computer would give another part on the next one."""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from pathlib import Path

from .errors import InputError

FONTS = {"plain": "Barlow-SemiBold.ttf", "stencil": "AllertaStencil-Regular.ttf", "slab": "ZillaSlab-Bold.ttf",
         "mono": "IBMPlexMono-SemiBold.ttf", "script": "LeckerliOne-Regular.ttf"}
LINE = 1.6            # from one line to the next, in letter heights
_AT = 100             # the size a typeface is measured at


def _path(font: str) -> str:
    return str(Path(__file__).with_name("fonts") / FONTS[font])


def typeface(font: str) -> bytes | None:
    """The file itself, for a window that shows the text in the letters it will get."""
    return Path(_path(font)).read_bytes() if font in FONTS else None


@lru_cache(maxsize=None)
def _letters(font: str):
    """The typeface itself, to ask which letters it has."""
    from OCP.Font import Font_FTFont, Font_FTFontParams
    from OCP.TCollection import TCollection_AsciiString

    face = Font_FTFont()
    if not face.Init(TCollection_AsciiString(_path(font)), Font_FTFontParams(), 0):
        raise InputError(f"the {font} letters of GaryCAD cannot be read", hint="Install GaryCAD again.")
    return face


def _drawn(line: str, size: float, font: str):
    """One line as flat faces. Its first letter begins near x = 0, and it stands on y = 0."""
    import build123d as b
    return b.Text(line, font_size=size, font_path=_path(font), text_align=(b.TextAlign.LEFT, b.TextAlign.BOTTOM))


@lru_cache(maxsize=None)
def _capital(font: str) -> tuple[float, float]:
    """How high an H is, and how far it begins above the line it stands on, for a size of 1."""
    box = _drawn("H", _AT, font).bounding_box()
    return box.size.Y / _AT, box.min.Y / _AT


def lines_of(text: str) -> list[str]:
    return [" ".join(line.split()) for line in unicodedata.normalize("NFC", text).strip("\n").splitlines()]


def _check(lines: list[str], font: str) -> None:
    for char in dict.fromkeys("".join(lines).replace(" ", "")):
        if not _letters(font).HasSymbol(char):
            other = next((name for name in FONTS if _letters(name).HasSymbol(char)), None)
            raise InputError(f"the {font} letters have no {char!r}", hint=f"The {other} letters have it." if other else "Leave it out.")


@lru_cache(maxsize=64)
def _flat(text: str, height: float, font: str, align: str) -> tuple:
    """The letters as flat faces around the origin, on the XY plane, the box around each, and the boxes around the insides of
    an O or a B. Their middle is the middle of the capitals, so a g or a comma does not push a line up."""
    import build123d as b

    from .occt import tight
    lines = lines_of(text)
    _check(lines, font)
    high, low = _capital(font)
    drawn = [(number, _drawn(line, height / high, font)) for number, line in enumerate(lines) if line]
    boxes = [flat.bounding_box() for _, flat in drawn]
    wide = max(box.size.X for box in boxes)
    first = ((len(lines) - 1) * LINE + 1) * height / 2 - height * (1 + low / high)        # where the first line stands
    faces = []
    for (number, flat), box in zip(drawn, boxes):
        spare = wide - box.size.X
        left = -wide / 2 + {"left": 0, "center": spare / 2, "right": spare}[align]
        faces += [face.moved(b.Location((left - box.min.X, first - number * LINE * height, 0))) for face in flat.faces()]
    letters = _joined(faces)
    return tuple(face.wrapped for face in letters), tuple(tight(face.wrapped) for face in letters), \
        tuple(tight(hole.wrapped) for face in letters for hole in face.inner_wires())


def _sizes(params: dict) -> tuple:
    return _flat(params["text"], params.get("letter_height") or 8.0, params.get("font") or "plain", params.get("align") or "center"), params.get("depth") or 0.6


def solid(params: dict, cut: bool = False):
    """The letters as solids: `depth` up from the XY plane, or down from it for a cut."""
    (faces, *_), depth = _sizes(params)
    return _solids(faces, depth, cut)


def _solids(faces, depth: float, cut: bool):
    return together([_raised(face, (0, 0, -depth if cut else depth)) for face in faces])


def _joined(faces: list) -> list:
    """Letters that run into each other, as handwriting does, become one face. Two solids in the same place are no part."""
    groups = []
    for face in faces:
        box, own = face.bounding_box(), [face]
        for group in [group for group in groups if any(_meet(box, other) for other, _ in group)]:
            groups.remove(group)
            own += [one for _, one in group]
        groups.append([(one.bounding_box(), one) for one in own])
    return [face for group in groups for face in ([group[0][1]] if len(group) == 1 else _fused([one for _, one in group]))]


def _fused(faces: list) -> list:
    """The curves stay as they were cut. Merged into longer ones, the kernel measures the area between them wrong by up to 1 %."""
    import build123d as b
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    from . import ops
    whole = ShapeUpgrade_UnifySameDomain(ops._exact("fuse", [faces[0].wrapped], [one.wrapped for one in faces[1:]]), False, True, False)
    whole.Build()
    return [b.Face(face) for face in _faces(whole.Shape())]


def _meet(a, b) -> bool:
    return a.min.X < b.max.X and b.min.X < a.max.X and a.min.Y < b.max.Y and b.min.Y < a.max.Y


# -- on a face -------------------------------------------------------------------------------------------------------
# The kernel's general cut looks at every pair of faces and takes seconds for a longer text. Letters that stand on one flat
# face need none of that: their outlines become holes in the face, and their sides and tops are put in beside it.

SNAP_MM = 1e-3        # a place is written down with four digits; the letters stand on the face, not a hair above it
_SPARE_MM = 0.01


def on_body(body, params: dict, transform: dict, mode: str, draft: bool = False):
    """`body` with the letters on it (`fuse`), sunk into it (`cut`), or what the two share (`common`). Those that hang over
    an edge or a hole go the general way, and only those."""
    from . import ops
    from .occt import as_face

    (faces, boxes, middles), depth = _sizes(params)
    cut, plain = mode == "cut", transform.get("scale") in (None, 1) and not transform.get("mirror")
    turned = [as_face(_loose(face, transform)) for face in faces]
    _, way, shift, on = _host(body, turned)
    by = [value * shift for value in way]
    good = [number for number in on if not _within(boxes[number], middles)] if plain and mode != "common" else []
    if good and not _room(body, [boxes[number] for number in good], transform, by, depth, cut):
        good = [number for number in good if _room(body, [boxes[number]], transform, by, depth, cut)]

    def general(some):
        return ops.boolean(body, _shifted(_loose(_solids(some, depth, cut), transform), by), mode, draft)
    rest = [face for number, face in enumerate(faces) if number not in good]
    if rest:
        body = general(rest)             # first, while the face is still plain
    if good:
        letters = [as_face(_shifted(turned[number], by)) for number in good]
        host = _host(body, letters)[0]
        made = _stitched(body, host, letters, way, depth, cut) if host is not None else body
        size = sum(abs(ops.volume(_raised(face, [value * depth for value in way]))) for face in letters)
        wanted = ops.volume(body) + (-size if cut else size)
        fits = abs(ops.volume(made) - wanted) <= 1e-4 * size + 1e-6 * abs(wanted) and ops._sound(made)
        body = made if fits else general([faces[number] for number in good])
    return body


def _within(box, others) -> bool:
    """The c of a \u00a9 stands in the middle of the ring, and not on the face the ring stands on."""
    return any(one[0] < box[0] and one[1] < box[1] and one[3] > box[3] and one[4] > box[4] for one in others)


def _loose(face, transform):
    from .scene import _apply_transform
    return _apply_transform(face, transform)


def together(shapes: list):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    out, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(out)
    for shape in shapes:
        builder.Add(out, shape)
    return out


def _raised(face, way):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    return BRepPrimAPI_MakePrism(face, gp_Vec(*way)).Shape()


def _shifted(shape, by):
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location

    aside = gp_Trsf()
    aside.SetTranslation(gp_Vec(*by))
    return shape.Moved(TopLoc_Location(aside))


def _plane(face):
    """(a point, the way the face looks) of a flat face, or None."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED

    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Plane:
        return None
    plane = surface.Plane()
    axis, at = plane.Axis().Direction(), plane.Location()
    way = np.array([axis.X(), axis.Y(), axis.Z()]) * (1 if plane.Direct() else -1) * (-1 if face.Orientation() == TopAbs_REVERSED else 1)
    return np.array([at.X(), at.Y(), at.Z()]), way


def _faces(shape) -> list:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    from .occt import as_face
    out, walk = [], TopExp_Explorer(shape, TopAbs_FACE)
    while walk.More():
        out.append(as_face(walk.Current()))
        walk.Next()
    return out


def solids(shape) -> list:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    from .occt import as_solid
    out, walk = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while walk.More():
        out.append(as_solid(walk.Current()))
        walk.Next()
    return out


def _host(body, letters: list):
    """(the face that most letters stand on, or None, the way the letters look, how far they are below it, which letters)."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN

    (at, way), starts = _plane(letters[0]), [_start(letter) for letter in letters]
    best = None, 0.0, []
    for face in _faces(body):
        flat = _plane(face)
        if flat is None or flat[1] @ way < 1 - 1e-12 or abs((flat[0] - at) @ way) > SNAP_MM:
            continue
        on = [number for number, start in enumerate(starts) if BRepClass_FaceClassifier(face, start, 2 * SNAP_MM).State() == TopAbs_IN]
        if len(on) > len(best[2]) or best[0] is None:
            best = face, float((flat[0] - at) @ way), on
    host, shift, on = best
    return host, way, shift, on


def _start(face):
    """A place on the outline of a letter."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    return BRep_Tool.Pnt_s(TopoDS.Vertex(TopExp_Explorer(face, TopAbs_VERTEX).Current()))


def _room(body, boxes, transform, shift, depth: float, cut: bool) -> bool:
    """Whether the rectangle around the letters has the body below it, all of it, and nothing above."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    from . import ops

    low_x, low_y, _, high_x, high_y, _ = [pick(values) for pick, values in zip((min, min, min, max, max, max), zip(*boxes))]
    below, above = (depth + _SPARE_MM, _SPARE_MM) if cut else (_SPARE_MM, depth + _SPARE_MM)
    for low, high, full in ((-below, 0, True), (0, above, False)):
        block = BRepPrimAPI_MakeBox(gp_Pnt(low_x - _SPARE_MM, low_y - _SPARE_MM, low), gp_Pnt(high_x + _SPARE_MM, high_y + _SPARE_MM, high)).Shape()
        block = _shifted(_loose(block, transform), shift)
        whole = ops.volume(block)
        try:
            shared = ops.volume(ops._exact("common", [body], [block]))
        except ops.OpError:
            return False
        if abs(shared - (whole if full else 0)) > 1e-6 * whole:
            return False
    return True


def _stitched(body, host, letters: list, way, depth: float, cut: bool):
    """The body with the outlines of the letters as holes in `host`, and their sides, tops and middles in place of it."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_SHELL, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Iterator, TopoDS_Shell, TopoDS_Solid

    builder, forward = BRep_Builder(), host.Orientation() == TopAbs_FORWARD
    ground = gp_Pln(gp_Pnt(*map(float, _plane(host)[0])), gp_Dir(*map(float, way)))
    rest, fresh = TopoDS.Face(host.EmptyCopied()), []
    rest.Orientation(TopAbs_FORWARD)
    old = TopoDS_Iterator(host.Oriented(TopAbs_FORWARD))
    while old.More():
        builder.Add(rest, old.Value())
        old.Next()
    for letter in letters:
        outside = BRepTools.OuterWire_s(letter)
        walk = TopExp_Explorer(letter, TopAbs_WIRE)
        while walk.More():               # seen from outside a wire runs around a letter with the letter on its left
            wire = TopoDS.Wire(walk.Current())
            if wire.IsSame(outside):
                builder.Add(rest, wire.Reversed() if forward else wire)
            else:                        # the middle of an O stays where it is
                fresh.append(BRepBuilderAPI_MakeFace(ground, TopoDS.Wire(wire.Reversed()), True).Face())
            walk.Next()
        for side in _faces(_raised(letter, [float(value) * (-depth if cut else depth) for value in way])):
            if not side.IsSame(letter):
                fresh.append(side.Reversed() if cut else side)
    rest.Orientation(host.Orientation())
    out = []
    for own in solids(body):
        solid = TopoDS_Solid()
        builder.MakeSolid(solid)
        shells = TopExp_Explorer(own, TopAbs_SHELL)
        while shells.More():
            faces = _faces(shells.Current())
            if any(face.IsSame(host) for face in faces):
                shell = TopoDS_Shell()
                builder.MakeShell(shell)
                for face in [*(face for face in faces if not face.IsSame(host)), rest, *fresh]:
                    builder.Add(shell, face)
                shell.Closed(True)
                builder.Add(solid, shell)
            else:
                builder.Add(solid, shells.Current())
            shells.Next()
        out.append(solid)
    return out[0] if len(out) == 1 else together(out)
