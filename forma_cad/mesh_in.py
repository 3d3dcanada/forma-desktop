"""The parts of a mesh file, in millimetres with Z up: 3MF, OBJ, GLB, glTF and STL.

    parts("lamp.3mf", data) -> [{name, color, points, triangles}]

A 3MF gives its objects where its plate puts them, with their names and colours. OBJ has no units, so its
numbers are taken as millimetres. glTF counts in metres with Y up."""
from __future__ import annotations

import io
import json
import math
import posixpath
import re
import zipfile
from array import array
from xml.etree import ElementTree
from xml.parsers import expat

import numpy as np

from .errors import InputError

FORMATS = (".stl", ".3mf", ".obj", ".glb", ".gltf")
UNPACKED_MAX = 1 << 30          # bytes of a 3MF once it is unpacked
_UNITS = {"micron": .001, "millimeter": 1, "centimeter": 10, "inch": 25.4, "foot": 304.8, "meter": 1000}


def parts(filename: str, data: bytes) -> list[dict]:
    kind = posixpath.splitext(filename.lower())[1]
    read = {".3mf": _3mf, ".obj": _obj, ".stl": _stl}.get(kind)
    try:
        found = read(data) if read else _glb(data, kind)
    except InputError:
        raise
    except Exception:  # noqa: BLE001 — a damaged file raises whatever its reader was doing at the time
        raise InputError(f"the file is damaged, or is not {'an' if kind in ('.stl', '.obj') else 'a'} {kind[1:].upper()} file",
                         hint="Export or download it again.") from None
    found = [part for part in found if len(part["triangles"])]
    if not found:
        raise InputError("the file has no triangles in it", hint="Export it again as a solid part.")
    for part in found:
        if not np.isfinite(part["points"]).all():
            raise InputError("the file is damaged: some of its corners have no place")
    return found


def sized(found: list[dict], mm: float) -> list[dict]:
    """All of it together `mm` long on its longest side, standing in the middle of the bed."""
    if not 0 < mm <= 10_000:
        raise InputError(f"a model is up to 10,000 mm long, not {mm:g}")
    low = np.min([part["points"].min(axis=0) for part in found], axis=0)
    high = np.max([part["points"].max(axis=0) for part in found], axis=0)
    longest = float((high - low).max())
    if not longest > 0:
        raise InputError("the file has no shape in it", hint="Export it again as a solid part.")
    foot = np.array([*(low + high)[:2] / 2, low[2]])
    return [{**part, "points": (part["points"] - foot) * (mm / longest)} for part in found]


def _part(name, color, points, triangles) -> dict:
    return {"name": (name or "").strip()[:80] or None, "color": color, "points": np.asarray(points, "f8").reshape(-1, 3),
            "triangles": np.asarray(triangles, "i8").reshape(-1, 3)}


def _moved(points, matrix, triangles):
    """Points through a 4 x 4 matrix, and the triangles turned over when it mirrors them."""
    placed = np.asarray(points, "f8") @ matrix[:3, :3].T + matrix[:3, 3]
    return placed, triangles[:, ::-1] if np.linalg.det(matrix[:3, :3]) < 0 else triangles


# -- 3MF ----------------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit(":", 1)[-1]


def _get(given: dict, name: str):
    """An attribute by its plain name, whatever extension it comes from."""
    return next((value for key, value in given.items() if _local(key) == name), None)


def _placed(text: str | None) -> np.ndarray:
    matrix = np.eye(4)
    if text:
        matrix[:3, :] = np.array([float(v) for v in text.split()]).reshape(4, 3).T
    return matrix


class _Model:
    """One model file of a 3MF, read as it goes by: a figure has millions of corners, and an object for each of them
    would take the memory of the whole computer."""

    def __init__(self, stream):
        self.objects, self.colors, self.items, self.scale = {}, {}, [], 1
        self._object = self._list = None
        self._built = False
        parser = expat.ParserCreate()
        parser.StartElementHandler, parser.EndElementHandler = self._start, self._end
        parser.ParseFile(stream)

    def _start(self, tag, given):
        if tag == "vertex":                          # by far the most
            self._corners.append(float(given["x"]))
            self._corners.append(float(given["y"]))
            self._corners.append(float(given["z"]))
            return
        if tag == "triangle":
            self._sides.append(int(given["v1"]))
            self._sides.append(int(given["v2"]))
            self._sides.append(int(given["v3"]))
            if self._one is not False:
                named = given.get("pid"), given.get("p1")
                self._one = named if self._one in (None, named) else False
            return
        tag = _local(tag)
        if tag in ("vertex", "triangle"):            # under a name of their own
            self._start(tag, {_local(key): value for key, value in given.items()})
        elif tag == "model":
            self.scale = _UNITS.get(given.get("unit", "millimeter"), 1)
        elif tag == "object":
            self._object = self.objects[given["id"]] = {**given, "mesh": None, "components": []}
        elif tag == "mesh":
            self._corners, self._sides, self._one = array("d"), array("i"), None
        elif tag == "component":
            self._object["components"].append(given)
        elif tag in ("basematerials", "colorgroup"):
            self._list = self.colors[given["id"]] = []
        elif tag == "base":
            self._list.append(given.get("displaycolor"))
        elif tag == "color":
            self._list.append(given.get("color"))
        elif tag == "build":
            self._built = True
        elif tag == "item" and self._built:
            self.items.append(given)

    def _end(self, tag):
        if _local(tag) == "mesh":
            self._object["mesh"] = np.frombuffer(self._corners, "f8").reshape(-1, 3), np.frombuffer(self._sides, "i4").reshape(-1, 3), self._one


def _3mf(data: bytes) -> list[dict]:
    archive = zipfile.ZipFile(io.BytesIO(data))
    if sum(entry.file_size for entry in archive.infolist()) > UNPACKED_MAX:
        raise InputError("the file is too large once it is unpacked")
    models: dict[str, _Model] = {}

    def model(path: str) -> _Model:
        path = path.lstrip("/")
        if path not in models:
            with archive.open(path) as stream:
                models[path] = _Model(stream)
        return models[path]

    start = "3D/3dmodel.model"
    if "_rels/.rels" in archive.namelist():
        for relation in ElementTree.fromstring(archive.read("_rels/.rels")):
            if (relation.get("Type") or "").endswith("/3dmodel"):
                start = relation.get("Target", start)
    first, found = model(start), []

    def walk(home: _Model, number: str, matrix, name, color, depth: int):
        if depth > 32:
            raise InputError("the parts of the file hold each other in a circle")
        thing = home.objects[number]
        if thing.get("type", "model") not in ("model", "solidsupport"):
            return
        name = thing.get("name") or name
        color = _listed(home, thing.get("pid"), thing.get("pindex") or 0) or color
        if thing["mesh"] and len(thing["mesh"][0]):
            points, triangles, one = thing["mesh"]
            if len(triangles) and not 0 <= triangles.min() <= triangles.max() < len(points):
                raise ValueError("a triangle names a corner that is not there")
            found.append(_part(name, _plain(color or (_listed(home, *one) if one else None)), *_moved(points * home.scale, matrix, triangles)))
        for inner in thing["components"]:
            other = _get(inner, "path")
            step = _placed(inner.get("transform"))
            step[:3, 3] *= home.scale
            walk(model(other) if other else home, inner.get("objectid"), matrix @ step, name, color, depth + 1)

    for item in first.items:
        if item.get("printable") == "0":
            continue
        other = _get(item, "path")
        matrix = _placed(item.get("transform"))
        matrix[:3, 3] *= first.scale
        walk(model(other) if other else first, item.get("objectid"), matrix, None, None, 0)
    return found


def _listed(home: _Model, group: str | None, index) -> str | None:
    """A colour of the file by its group and its number there."""
    listed = home.colors.get(group, [])
    return listed[int(index)] if index is not None and int(index) < len(listed) else None


def _plain(color: str | None) -> str | None:
    """"#RRGGBBAA" as GaryCAD writes colours."""
    if not color or len(color) not in (7, 9) or color[0] != "#":
        return None
    int(color[1:], 16)
    return color[:7].lower()


# -- OBJ ----------------------------------------------------------------------

def _obj(data: bytes) -> list[dict]:
    corners, groups, now, sides = array("d"), {}, None, None
    for line in io.BytesIO(data.replace(b"\\\n", b" ") if b"\\\n" in data else data):
        word, *rest = line.split() or [b""]
        if word == b"v":
            corners.extend(map(float, rest[:3]))
        elif word in (b"o", b"g"):
            now, sides = b" ".join(rest).decode("utf-8", "replace") or now, None
        elif word == b"f":
            if sides is None:
                sides = groups.setdefault(now, array("q"))
            count, ring = len(corners) // 3, [int(corner.partition(b"/")[0]) for corner in rest]
            ring = [c - 1 if c > 0 else count + c for c in ring]
            for k in range(1, len(ring) - 1):
                sides.extend((ring[0], ring[k], ring[k + 1]))
    points, found = np.frombuffer(corners, "f8").reshape(-1, 3), []
    if any(len(sides) and not 0 <= min(sides) <= max(sides) < len(points) for sides in groups.values()):
        raise ValueError("a face names a corner that is not there")
    for name, sides in groups.items():
        used, triangles = np.unique(np.frombuffer(sides, "i8"), return_inverse=True)
        found.append(_part(name, None, points[used], triangles.reshape(-1, 3)))
    if len(found) > 1 and not all(_closed(part) for part in found):
        # Groups may only sort the faces of one part. It is one part when a group is not closed by itself.
        return [_part(None, None, points, np.concatenate([np.frombuffer(sides, "i8") for sides in groups.values()]))]
    return found


def _closed(part: dict) -> bool:
    _, corner = np.unique(np.round(part["points"], 6), axis=0, return_inverse=True)
    t = corner.reshape(-1)[part["triangles"]]
    edges = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    _, count = np.unique(edges, axis=0, return_counts=True)
    return bool((count % 2 == 0).all())


# -- STL and glTF -------------------------------------------------------------

_FACET = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("more", "<u2")])


def _stl(data: bytes) -> list[dict]:
    """The triangles in the order of the file. A binary STL says how many there are; some begin with "solid" all the same."""
    count = int.from_bytes(data[80:84], "little") if len(data) >= 84 else 0
    if count and len(data) >= 84 + 50 * count:
        corners = np.frombuffer(data, _FACET, count, 84)["corners"].astype("f8")
    elif data[:400].lstrip()[:5].lower() == b"solid" and b"vertex" in data:
        found = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
        corners = np.array(found, "S32").astype("f8")
        if len(corners) % 3:
            raise InputError("the file ends in the middle", hint="Download or export it again.")
    elif count and len(data) > 134 and count < 1 << 27:
        raise InputError("the file ends in the middle", hint="Download or export it again.")
    else:
        raise ValueError("no STL")
    return [_part(None, None, corners, np.arange(corners.size // 3).reshape(-1, 3))]


def _glb(data: bytes, kind: str) -> list[dict]:
    import trimesh
    opened = trimesh.load(io.BytesIO(data), file_type=kind[1:], process=False)
    upright = np.array([[1000, 0, 0, 0], [0, 0, -1000, 0], [0, 1000, 0, 0], [0, 0, 0, 1]], "f8")
    colors, found = _materials(data), []
    order = list(opened.geometry)
    for node in sorted(opened.graph.nodes_geometry, key=lambda node: order.index(opened.graph[node][1])):
        matrix, name = opened.graph[node]
        mesh = opened.geometry[name]
        if hasattr(mesh, "faces"):
            points, triangles = _moved(mesh.vertices, upright @ matrix, np.asarray(mesh.faces))
            found.append(_part(node, _shown(colors.get(getattr(getattr(mesh.visual, "material", None), "name", None))),
                               points, triangles))
    return found


def _materials(data: bytes) -> dict:
    """The colour of every named material, as the file has it; trimesh rounds them."""
    start = data[20:20 + int.from_bytes(data[12:16], "little")] if data[:4] == b"glTF" else data
    return {one.get("name"): one.get("pbrMetallicRoughness", {}).get("baseColorFactor")
            for one in json.loads(start).get("materials", [])}


def _shown(factor) -> str | None:
    """glTF gives a colour as linear light; a screen colour is what GaryCAD stores."""
    if factor is None:
        return None
    bent = [12.92 * v if v <= .0031308 else 1.055 * math.pow(v, 1 / 2.4) - .055 for v in factor[:3]]
    return "#" + "".join(f"{round(255 * min(max(v, 0), 1)):02x}" for v in bent)
