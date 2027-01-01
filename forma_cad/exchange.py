"""Exact files out: STEP, STL, 3MF, GLB, DXF and SVG.

A part to write is {name, color, shape}: a colour is "#rrggbb" or None, and the shape stands where it
should be in the file. STEP and DXF hold the exact geometry. STL, 3MF and GLB hold triangles that stray
from it by at most `LINEAR_MM`, and every part is closed: neighbouring faces share their corners.
"""
from __future__ import annotations

import math
import os
import re
import struct
import zipfile
from xml.sax.saxutils import quoteattr

import numpy as np

from . import net
from .errors import InputError, OpError

LINEAR_MM, ANGULAR_RAD = 0.03, 0.2
PLAIN = "#c4cbd4"              # a part without a colour of its own
_JOIN_MM = 1e-3                # corners nearer than this are one corner
FORMATS = {"step": ".step", "stl": ".stl", "3mf": ".3mf", "glb": ".glb", "dxf": ".dxf", "svg": ".svg"}
OF_A_FACE = ("dxf", "svg")      # the outline of one flat side
STRAY_MM = 0.01                 # of the straight lines that stand for a free curve in an SVG


def write(parts: list[dict], kind: str, path: str, *, linear: float = LINEAR_MM, angular: float = ANGULAR_RAD, plate=None) -> str:
    """Write every part to one file of this kind, all of it or none of it. Returns the path. With `plate`, the size of a
    printer, a 3MF has every part on a plate of its own."""
    if not parts:
        raise InputError("there is nothing to export yet", hint="Add a body first.")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    waiting = f"{path}.{os.getpid()}{FORMATS[kind]}"
    try:
        if kind == "step":
            _step(parts, waiting)
        else:
            meshes = [_Mesh(part, linear, angular) for part in parts]
            if plate:
                _on_plates(meshes, plate)
            {"stl": _stl, "3mf": _3mf, "glb": _glb}[kind](meshes, waiting)
        os.replace(waiting, path)
    finally:
        if os.path.exists(waiting):
            os.unlink(waiting)
    return path


def write_each(parts: list[dict], path: str) -> str:
    """An STL for every part, together in a zip."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    waiting, names = f"{path}.{os.getpid()}", set()
    try:
        with zipfile.ZipFile(f"{waiting}.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for part in parts:
                bare = " ".join(re.sub(r"[^\w ,-]+", " ", part.get("name") or "part").split())[:60].strip() or "part"
                name, number = bare, 2
                while name.lower() in names:
                    name, number = f"{bare} {number}", number + 1
                names.add(name.lower())
                _stl([_Mesh(part, LINEAR_MM, ANGULAR_RAD)], f"{waiting}.stl")
                archive.write(f"{waiting}.stl", f"{name}.stl")
        os.replace(f"{waiting}.zip", path)
    finally:
        for end in (".zip", ".stl"):
            if os.path.exists(waiting + end):
                os.unlink(waiting + end)
    return path


PLATE_GAP = 1.2                # plates stand this many times their width apart, in PrusaSlicer, OrcaSlicer and Bambu Studio
PIN = re.compile(r", pin \d+$")  # what body.split calls the pins it makes (document.py)


def _on_plates(meshes, size) -> None:
    """Move every part to the middle of a plate of its own, down on the bed. Pins lie in front of the first part."""
    wide, deep = size[0], size[1]
    parts = [mesh for mesh in meshes if not PIN.search(mesh.name)] or meshes
    columns = math.ceil(math.sqrt(len(parts)))
    for number, mesh in enumerate(parts):
        low, high = mesh.points.min(axis=0), mesh.points.max(axis=0)
        middle = [wide * (PLATE_GAP * (number % columns) + 0.5), deep * (0.5 - PLATE_GAP * (number // columns)), (high[2] - low[2]) / 2]
        mesh.points, mesh.plate = mesh.points + middle - (low + high) / 2, number + 1
    front = parts[0].points[:, :2].min(axis=0)
    for number, mesh in enumerate(mesh for mesh in meshes if mesh not in parts):
        points = mesh.points - mesh.points.mean(axis=0)
        way = np.linalg.svd(points, full_matrices=False)[2][0]           # along the pin
        side = np.cross([0, 0, 1], way) if abs(way[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
        side /= np.linalg.norm(side)
        points = points @ np.array([way, side, np.cross(way, side)]).T
        low, high = points.min(axis=0), points.max(axis=0)
        mesh.points = points - low + [front[0], front[1] - (number + 1) * (high[1] - low[1] + 4) - 2, 0]
        mesh.plate = 1


# -- triangles ----------------------------------------------------------------

class _Mesh:
    def __init__(self, part: dict, linear: float, angular: float):
        from . import bodies
        self.name, self.color = part.get("name") or "part", part.get("color") or PLAIN
        self.plate = None
        self.colored, self.kept = bool(part.get("color")), isinstance(part["shape"], net.Net)
        if self.kept:                                    # its own triangles, every one of them
            whole = net.clear(part["shape"])
            self.points, self.triangles = whole.points, whole.triangles
            return
        found = bodies.unpack(bodies.mesh(part["shape"], (linear, angular)))
        self.points, self.triangles = joined(found["positions"].astype("f8"), found["index"].astype("i8"))
        if not len(self.triangles):
            raise OpError(f"{self.name} has no surface to export")


def joined(points, triangles):
    """The same triangles with one corner where several faces had each their own."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    pairs = cKDTree(points).query_pairs(_JOIN_MM, output_type="ndarray")
    links = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(len(points), len(points)))
    count, label = connected_components(links, directed=False)
    first = np.full(count, len(points))
    np.minimum.at(first, label, np.arange(len(points)))
    triangles = label[triangles]
    a, b, c = triangles.T
    return points[first], triangles[(a != b) & (b != c) & (a != c)]


# -- formats ------------------------------------------------------------------

def _step(parts, path) -> None:
    """Every part is a product of its own, with its name and colour."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    from .occt import NamedStepWriter

    document = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colors = XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    for part in parts:
        # A copy that stands where the body stands: two bodies may be one geometry in two places, and
        # the file would give them one name, or an assembly around each.
        shape = part["shape"]
        shape = BRepBuilderAPI_Transform(shape.Located(TopLoc_Location()), shape.Location().Transformation(), True).Shape()
        label = shapes.AddShape(shape, False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(part.get("name") or "part", True))
        if part.get("color"):
            colors.SetColor(label, Quantity_Color(*_rgb(part["color"]), Quantity_TypeOfColor.Quantity_TOC_sRGB),
                            XCAFDoc_ColorType.XCAFDoc_ColorSurf)
    writer = NamedStepWriter()
    writer.SetNameMode(True)
    writer.SetColorMode(True)
    if not writer.Transfer(document) or writer.Write(path) != IFSelect_RetDone:
        raise OpError("the kernel could not write the STEP file")


def _linear(color: str) -> tuple[float, float, float]:
    """A screen colour as linear light, which glTF asks for."""
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    shown = Quantity_Color(*_rgb(color), Quantity_TypeOfColor.Quantity_TOC_sRGB)
    return shown.Red(), shown.Green(), shown.Blue()


def _rgb(color: str) -> tuple[float, float, float]:
    return tuple(int(color[at:at + 2], 16) / 255 for at in (1, 3, 5))


def _stl(meshes, path) -> None:
    write_triangles(np.concatenate([mesh.points[mesh.triangles] for mesh in meshes]).reshape(-1, 3), None, path)


def write_triangles(points, triangles, path: str) -> None:
    """A binary STL of these points, by the corners `triangles` names or each three in turn."""
    corners = (points if triangles is None else points[triangles]).reshape(-1, 3, 3)
    row = np.zeros(len(corners), dtype=[("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("extra", "<u2")])
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    row["normal"] = normal / np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
    row["corners"] = corners
    with open(path, "wb") as f:
        f.write(b"GaryCAD, millimetres".ljust(80) + struct.pack("<I", len(row)))
        f.write(row.tobytes())


_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>"""
_RELATIONS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>"""


def _3mf(meshes, path) -> None:
    """One object per part, named, each with its colour as a base material."""
    head = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
           'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n<metadata name="Application">GaryCAD</metadata>\n'
           '<resources>\n<basematerials id="1">\n']
    head += [f'<base name={quoteattr(mesh.name)} displaycolor="{mesh.color.upper()}"/>\n' for mesh in meshes]
    head.append("</basematerials>\n")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELATIONS)
        with archive.open("3D/3dmodel.model", "w", force_zip64=True) as out:
            out.write("".join(head).encode())
            for number, mesh in enumerate(meshes):
                out.write(f'<object id="{number + 2}" type="model" name={quoteattr(mesh.name)} pid="1" pindex="{number}"><mesh><vertices>\n'.encode())
                # A scan has triangles so small that six digits would push its corners together.
                _rows(out, '<vertex x="%.9g" y="%.9g" z="%.9g"/>\n' if mesh.kept else '<vertex x="%.6g" y="%.6g" z="%.6g"/>\n', mesh.points)
                out.write(b"</vertices><triangles>\n")
                _rows(out, '<triangle v1="%d" v2="%d" v3="%d"/>\n', mesh.triangles)
                out.write(b"</triangles></mesh></object>\n")
            items = "".join(f'<item objectid="{number + 2}"/>\n' for number in range(len(meshes)))
            out.write(f"</resources>\n<build>\n{items}</build>\n</model>\n".encode())
        if any(mesh.plate for mesh in meshes):
            archive.writestr("Metadata/model_settings.config", _plates(meshes))


def _plates(meshes) -> str:
    """Which part is on which plate, as OrcaSlicer and Bambu Studio write it down. Other slicers go by where the parts are."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<config>"]
    lines += [f'<object id="{number}"><metadata key="name" value={quoteattr(mesh.name)}/></object>' for number, mesh in enumerate(meshes, 2)]
    for plate in sorted({mesh.plate for mesh in meshes}):
        held = "".join(f'<model_instance><metadata key="object_id" value="{number}"/><metadata key="instance_id" value="0"/></model_instance>'
                       for number, mesh in enumerate(meshes, 2) if mesh.plate == plate)
        lines.append(f'<plate><metadata key="plater_id" value="{plate}"/><metadata key="plater_name" value=""/>{held}</plate>')
    return "\n".join([*lines, "</config>", ""])


def _rows(out, line: str, rows) -> None:
    """One line for each row, some thousand at a time."""
    for at in range(0, len(rows), 20_000):
        some = rows[at:at + 20_000]
        out.write((line * len(some) % tuple(some.reshape(-1).tolist())).encode())


def _glb(meshes, path) -> None:
    """glTF counts in metres with Y up, so the parts hang on one node that turns and scales them."""
    import trimesh
    scene = trimesh.Scene(base_frame="GaryCAD")
    upright = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float) @ np.diag([.001, .001, .001, 1])
    names, colors = set(), {}
    for mesh in meshes:
        name, number = mesh.name, 2
        while name in names:
            name, number = f"{mesh.name} {number}", number + 1
        names.add(name)
        colors[name] = [*_linear(mesh.color), 1.0]
        material = trimesh.visual.material.PBRMaterial(
            name=name, baseColorFactor=[255, 255, 255, 255], metallicFactor=0.0, roughnessFactor=0.6)
        shown = trimesh.Trimesh(mesh.points, mesh.triangles, process=False,
                                visual=trimesh.visual.TextureVisuals(material=material))
        # Flat shading keeps an edge an edge: a corner shared by two faces would round it. A scan is sent without
        # normals, which means flat as well, in a quarter of the room.
        if not mesh.kept:
            shown.unmerge_vertices()
        scene.add_geometry(shown, node_name=name, geom_name=name, transform=upright)

    def exactly(tree):
        # trimesh rounds a colour to 255 steps of linear light, too coarse for a dark one.
        for material in tree["materials"]:
            material["pbrMetallicRoughness"]["baseColorFactor"] = colors[material["name"]]
    with open(path, "wb") as f:
        f.write(scene.export(file_type="glb", tree_postprocessor=exactly))


def _flat(face, kind: str):
    """A flat face laid on the drawing plane, about its middle and seen from outside the part."""
    import build123d as b
    face = b.Face(face)
    if face.geom_type != b.GeomType.PLANE:
        raise InputError(f"{'an' if kind == 'svg' else 'a'} {kind.upper()} is drawn from a flat face, and this one is curved", hint="Pick a flat face.")
    normal, centre = face.normal_at(), face.center()
    across = b.Vector(1, 0, 0) if abs(normal.Z) > 0.999 else b.Vector(0, 0, 1).cross(normal)
    return b.Plane(origin=centre, x_dir=across, z_dir=normal).to_local_coords(face)


def write_svg(face, path: str) -> str:
    """The outline and holes of one flat face as one filled shape, full size in millimetres. Lines and arcs stay what they are;
    any other curve becomes short straight lines that stray at most STRAY_MM."""
    import build123d as b
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    flat = _flat(face, "svg")
    box = flat.bounding_box()
    left, top, wide, high = box.min.X, box.max.Y, box.size.X, box.size.Y

    def at(point) -> str:
        return f"{round(point.X - left, 5) + 0.0:g} {round(top - point.Y, 5) + 0.0:g}"      # a picture's y runs down

    def run(wire) -> str:
        edges, out, here = wire.order_edges(), [], None
        if len(edges) > 1:                      # an edge may be told from either end: begin at the one the second does not touch
            here = max((edges[0] @ 0, edges[0] @ 1), key=lambda end: min((end - (edges[1] @ t)).length for t in (0, 1)))
        for edge in edges:
            arc = edge.geom_type == b.GeomType.CIRCLE
            if arc:                             # in two halves, so that a whole circle can be said as well
                points = [edge @ 0, edge @ 0.5, edge @ 1]
            elif edge.geom_type == b.GeomType.LINE:
                points = [edge @ 0, edge @ 1]
            else:
                steps = GCPnts_QuasiUniformDeflection(edge.geom_adaptor(), STRAY_MM)
                points = [b.Vector(steps.Value(n)) for n in range(1, steps.NbPoints() + 1)]
            if here is not None and (points[-1] - here).length < (points[0] - here).length:
                points.reverse()
            if not out:
                out.append(f"M{at(points[0])}")
            if arc:
                r, quarter = f"{round(edge.radius, 5):g}", (points[1] - edge.arc_center).cross((points[0] - edge.arc_center)).Z
                if abs(quarter) < 1e-9 * edge.radius ** 2:      # a whole circle: which way round does not matter
                    quarter = 1
                out += [f"A{r} {r} 0 0 {int(quarter > 0)} {at(point)}" for point in points[1:]]
            else:
                out += [f"L{at(point)}" for point in points[1:]]
            here = points[-1]
        return "".join(out) + "Z"

    shape = " ".join(run(wire) for wire in [flat.outer_wire(), *flat.inner_wires()])
    size = f"{round(wide, 5):g}", f"{round(high, 5):g}"
    text = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size[0]}mm" height="{size[1]}mm" viewBox="0 0 {size[0]} {size[1]}">'
            f'<path fill="#000" fill-rule="evenodd" d="{shape}"/></svg>\n')
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    waiting = f"{path}.{os.getpid()}.part"
    with open(waiting, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(waiting, path)
    return path


def write_dxf(face, path: str) -> str:
    """The outline and holes of one flat face, full size in millimetres, seen from outside the part."""
    import build123d as b
    flat = _flat(face, "dxf")
    drawing = b.ExportDXF(unit=b.Unit.MM)
    drawing.add_layer("CUT")
    drawing.add_shape(flat, layer="CUT")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    waiting = f"{path}.{os.getpid()}.dxf"
    drawing.write(waiting)
    os.replace(waiting, path)
    return path
