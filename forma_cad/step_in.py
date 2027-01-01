"""The parts of a STEP file: one entry for each solid, with the name and colour the file gives it."""
from __future__ import annotations

import os
import re

from . import worker
from .errors import InputError, OpError, OpTimeout

READ_S, READ_S_PER_MB = 30, 5        # several times what a sound file takes
_tried: set[tuple] = set()          # files that came through: (path, size, time)


def parts(path: str, *, here: bool = False) -> list[dict]:
    """[{name, color, shape}], every shape where the assembly puts it. Raises InputError when the file
    holds no solid. `here` is for a program that has a process to itself."""
    how = brep_solids if path.lower().endswith(".brep") else step_solids
    found = how(path, tried=True) if here else _apart(how.__name__, path)
    return [{**part, "shape": worker.read_brep(part["shape"])} for part in found]


def load(path: str):
    """A whole STEP file as one shape."""
    return worker.read_brep(_apart("whole", path))


def _apart(how: str, path: str):
    """Read a file in the worker. One wrong line in a STEP file brings the kernel down in one case of ten, and a big
    file keeps it busy for a minute, in which the service could not answer."""
    file = os.stat(path)
    this, limit = (os.path.realpath(path), file.st_size, file.st_mtime_ns), READ_S + READ_S_PER_MB * file.st_size / 1e6
    try:
        read = worker.call(f"forma_cad.step_in:{how}", {"path": path, "tried": this in _tried}, limit)
        _tried.add(this)
        return read
    except worker.WorkerDied:
        raise InputError("the file is damaged: the CAD kernel crashed over it",
                         hint="Export it again from the program that made it.") from None
    except OpTimeout:
        raise InputError(f"the file could not be read in {limit:.0f} seconds",
                         hint="It may be damaged. Export it again, with fewer parts if it has many.") from None
    except worker.JobError as exc:
        raise (InputError if exc.kind == InputError.kind else OpError)(str(exc), hint=exc.hint) from None


# -- what runs in the worker --------------------------------------------------

def whole(path: str, tried: bool) -> bytes:
    from .geometry import load_shape

    shape = load_shape(path)
    if not tried:
        _try_out(shape)
    return worker.write_brep(shape)


def _try_out(shape) -> None:
    """Do with a part what the service does with it next, so that one that crashes the kernel does it here."""
    from . import bodies

    try:
        bodies.describe(shape)
        bodies.mesh(shape)
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        raise InputError("the file is damaged: a part in it cannot be measured or drawn",
                         hint="Export it again from the program that made it.") from None


def _sent(parts: list[dict], tried: bool) -> list[dict]:
    if not tried:
        for part in parts:
            _try_out(part["shape"])
    return [{**part, "shape": worker.write_brep(part["shape"])} for part in parts]


def step_solids(path: str, tried: bool) -> list[dict]:
    from OCP.collections import Sequence_TDF_Label
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    from .occt import NamedStepReader

    document = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    reader = NamedStepReader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    try:
        opened = reader.ReadFile(path) == IFSelect_RetDone and reader.Transfer(document)
    except Exception:  # noqa: BLE001 — a damaged file raises whatever the kernel was doing at the time
        opened = False
    if not opened:
        raise InputError("the file is damaged, or is not a STEP file")
    free, found = Sequence_TDF_Label(), []
    XCAFDoc_DocumentTool.ShapeTool_s(document.Main()).GetFreeShapes(free)
    for number in range(1, free.Length() + 1):
        _walk(free.Value(number), TopLoc_Location(), None, None, found)
    if not found:
        raise InputError("the file has no solid part in it, only surfaces or curves",
                         hint="Export it again as a solid from the program that made it.")
    return _sent(found, tried)


def _walk(label, place, name: str | None, color: str | None, found: list[dict]) -> None:
    """One part or assembly of the file. What stands closest to a solid names and colours it, and what
    is said of one copy of a part goes before what is said of the part."""
    from OCP.collections import Sequence_TDF_Label
    from OCP.TDF import TDF_Label
    from OCP.XCAFDoc import XCAFDoc_ShapeTool as Shapes

    part = label
    if Shapes.IsReference_s(label):
        part = TDF_Label()
        Shapes.GetReferredShape_s(label, part)
        place = place.Multiplied(Shapes.GetLocation_s(label))
    name = _name(label) or _name(part) or name
    color = _color(label) or _color(part) or color
    if Shapes.IsAssembly_s(part):
        inside = Sequence_TDF_Label()
        Shapes.GetComponents_s(part, inside)
        for number in range(1, inside.Length() + 1):
            _walk(inside.Value(number), place, name, color, found)
        return
    from .geometry import solids_in
    shape = Shapes.GetShape_s(part)
    solids = solids_in(shape)
    for number, solid in enumerate(solids, 1):
        called = f"{name} {number}" if name and len(solids) > 1 else name
        found.append({"name": called[:80] if called else None, "color": color or _surface_color(part, solid),
                      "shape": solid.Moved(place)})


def _name(label) -> str | None:
    """The name a person gave. A writer that has none puts a number there, or an arrow to the part."""
    from OCP.TDataStd import TDataStd_Name

    held = TDataStd_Name()
    if not label.FindAttribute(TDataStd_Name.GetID_s(), held):
        return None
    name = "".join(held.Get().ToExtString()).strip()
    return None if not name or name.startswith(("=>", "NAUO")) or name in ("COMPOUND", "SOLID", "ASSEMBLY", "Open CASCADE STEP translator") else name


def brep_solids(path: str, tried: bool) -> list[dict]:
    """The solids of the kernel's own file, text or binary."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    from .geometry import solids_in

    with open(path, "rb") as f:
        data = f.read()
    try:
        if b"Open CASCADE Topology" in data[:64]:
            shape = worker.read_brep(data)
        elif b"\nTShapes " in data and re.search(rb"[+\-ie]\d+ \d+\s*$", data[-64:]):
            # A text file ends by naming its shape. One that was cut short keeps the kernel reading for ever.
            shape = TopoDS_Shape()
            BRepTools.Read_s(shape, path, BRep_Builder())
        else:
            shape = TopoDS_Shape()
        solids = [] if shape.IsNull() else [solid for solid in solids_in(shape) if BRepCheck_Analyzer(solid).IsValid()]
    except Exception:  # noqa: BLE001 — as for a damaged STEP file
        solids = []
    if not solids:
        raise InputError("the file is damaged, or has no solid in it", hint="Export it again as a solid part.")
    return _sent([{"name": None, "color": None, "shape": solid} for solid in solids], tried)


def _color(label) -> str | None:
    from OCP.Quantity import Quantity_Color
    from OCP.XCAFDoc import XCAFDoc_ColorTool, XCAFDoc_ColorType

    color = Quantity_Color()
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen, XCAFDoc_ColorType.XCAFDoc_ColorCurv):
        if XCAFDoc_ColorTool.GetColor_s(label, kind, color):
            return _hex(color)
    return None


def _surface_color(label, solid) -> str | None:
    """The colour of the largest coloured face, for a file that colours faces and not parts."""
    from OCP.Quantity import Quantity_Color
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool
    from .geometry import enumerate_faces

    tool, color, best = XCAFDoc_DocumentTool.ColorTool_s(label), Quantity_Color(), (0.0, None)
    for shape, size in [(solid, float("inf")), *((face.face, face.area) for face in enumerate_faces(solid))]:
        if size > best[0] and tool.GetColor(shape, XCAFDoc_ColorType.XCAFDoc_ColorSurf, color):
            best = (size, _hex(color))
    return best[1]


def _hex(color) -> str:
    # The kernel keeps linear light; a screen colour is sRGB.
    from OCP.Quantity import Quantity_TypeOfColor
    shown = color.Values(Quantity_TypeOfColor.Quantity_TOC_sRGB)
    return "#" + "".join(f"{round(max(0.0, min(1.0, value)) * 255):02x}" for value in shown)
