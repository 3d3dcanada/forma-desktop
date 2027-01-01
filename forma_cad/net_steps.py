"""The steps of a body that has triangles in it, played one after the other like those of a drawn body (scene.py).

A step of type `mesh` brings a file's triangles in. What comes before it can be drawn CAD: that is built exactly, and
becomes fine triangles where the first mesh meets it, so its sizes can still be changed. From there on Manifold does the
work, on every triangle."""
from __future__ import annotations

import hashlib
import math
import os

import numpy as np

from . import catalogue, net, stop
from .errors import InputError, OpError
from .net import Net

PROUD_MM = 0.05                     # how far a cut begins above the surface it was put on
FINE_MM, FINE_RAD = 0.05, 0.2       # how far the triangles of a CAD body stray from it
KEPT_MAX = 4_000_000                # triangles of earlier steps held, all bodies together
NO_EDGES = "This is a scanned shape. It has no true edges to round."
INSTEAD = "Cut, hole, join and hollow work on it as it is. Or turn it into a CAD part first."
WORKS = {"trim", "mirror", "linear_pattern", "circular_pattern", "shell", *catalogue.MESH_MODIFIERS}
DOING = {"mesh": "reading its triangles", "trim": "cutting", "hole": "making the hole", "shell": "hollowing it", "hollow": "hollowing it",
         "fill": "filling it", "mend": "fixing it", "lighten": "making it lighter"}
WHEN_OPEN = {"resize", "lighten", "mend"}

_kept = net.Budget(KEPT_MAX, 40)
_files = net.Budget(KEPT_MAX, 40)


def has_mesh(features) -> bool:
    """Is there a mesh among these steps, or inside a group of them? Features as dicts or as scene.Feature."""
    for feature in features:
        kind, params = (feature["type"], feature.get("params")) if isinstance(feature, dict) else (feature.type, feature.params)
        if kind == "mesh" or kind == "group" and has_mesh((params or {}).get("_children") or []):
            return True
    return False


def refuse(kind: str) -> None:
    """The one plain reason for a tool that needs true faces."""
    if kind in catalogue.MODIFIERS and kind not in WORKS:
        raise InputError(NO_EDGES, hint=INSTEAD)


def read(source: str) -> Net:
    """The triangles of a file in a project. `source` is relative to the data folder, as in an import step."""
    from . import paths
    found = _files.take(source)
    if found is None:
        path = os.path.realpath(os.path.join(paths.DATA_ROOT, source))
        if not path.startswith(os.path.realpath(paths.PROJECTS_ROOT) + os.sep) or not os.path.isfile(path):
            raise InputError(f"the file of this shape is not in the project: {os.path.basename(source)}", hint="Bring the shape in again.")
        with open(path, "rb") as file:
            found = net.unpacked(file.read())
        _files.put(source, found, found.weight)
    return found


def evaluate(features: list, cache: dict | None = None):
    """The net these steps make, or the CAD shape when none of them has a mesh."""
    from . import scene
    first = next((i for i, feature in enumerate(features) if has_mesh([feature])), len(features))
    if first == len(features):
        return scene.evaluate(features, cache)
    marks, running = [], hashlib.sha256()
    for digest in scene._compute_digests(features):
        running.update(digest.encode() + b"\0")
        marks.append(running.hexdigest())
    start = next((i + 1 for i in range(len(features) - 1, first - 1, -1) if _kept.take(marks[i]) is not None), first)
    made = _kept.take(marks[start - 1]) if start > first else _fine(scene.evaluate(features[:first], cache)) if first else None
    for i in range(start, len(features)):
        stop.say(f"{DOING.get(features[i].type, 'working on it')}, step {i + 1} of {len(features)}")
        made = _step(made, features[i])
        _kept.put(marks[i], made, made.weight)
    return made


def _step(made: Net | None, feature) -> Net:
    from . import scene
    catalogue.check_mode(feature.mode)
    if feature.type in catalogue.MODIFIERS:
        refuse(feature.type)
        if made is None:
            raise OpError(f"modifier {feature.type!r} has no body to act on")
        if not made.closed and feature.type not in WHEN_OPEN:
            net.solid(made)                       # says what to do about it
        return _TOOLS[feature.type](made, feature)
    if feature.type == "mesh":
        piece = _moved(read(feature.params["source"]), feature.transform)
    elif feature.type == "group":
        inner = evaluate(scene._group_children(feature))
        piece = _moved(inner, feature.transform) if isinstance(inner, Net) else _fine(scene._apply_transform(inner, feature.transform))
    else:
        piece = _fine(_drawn(feature, made))
        if feature.mode == "cut" and feature.type in ("hole", "text"):
            piece = _proud(piece, feature.transform)
    if made is None:
        if feature.mode != "add":
            raise OpError(f"{feature.mode!r} needs a solid to act on: this is the first body")
        return piece
    one, two = net.solid(made), net.solid(piece)
    return net.of(one + two if feature.mode == "add" else one - two if feature.mode == "cut" else one ^ two)


def _drawn(feature, made: Net | None):
    """The CAD shape of a drawn step. A hole through all of it is as long as this body needs, and no longer."""
    from . import scene
    if feature.type == "hole" and not feature.params.get("depth") and made is not None:
        low, high = made.box
        reach = float(np.linalg.norm(high - low) + np.linalg.norm(np.asarray(feature.transform.get("pos") or [0, 0, 0]) - (low + high) / 2))
        feature = scene.Feature(feature.id, "hole", {**feature.params, "depth": reach + 1}, feature.transform, feature.mode)
    return scene._piece_solid(feature)


def _fine(shape) -> Net:
    """A CAD shape as triangles that stray from it by FINE_MM at most."""
    from . import bodies, exchange
    if shape is None:
        raise OpError("there is nothing in it")
    laid = bodies.unpack(bodies.mesh(shape, (FINE_MM, FINE_RAD)))
    points, triangles = exchange.joined(laid["positions"].astype("f8"), laid["index"].astype("i8"))
    made, _ = net.mended(points, triangles)
    if not made.closed:
        raise OpError("the shape is not closed, so nothing can be cut from it or joined to it")
    return made


def _proud(piece: Net, transform: dict) -> Net:
    """Its mouth a little higher. A mouth that lies in the surface, or a hair under it, leaves a skin over the hole."""
    out = _turn((transform or {}).get("rot") or {})[:, 2]
    height = piece.points @ out
    return Net(piece.points + np.outer(height > height.max() - 1e-3, PROUD_MM * out), piece.triangles, piece.closed)


def _turn(rot: dict) -> np.ndarray:
    from .document import rotation
    if "axis" in rot:
        x, y, z = np.asarray(rot["axis"], "f8") / np.linalg.norm(rot["axis"])
        angle, cross = math.radians(rot.get("angle_deg") or 0), np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        return np.eye(3) + math.sin(angle) * cross + (1 - math.cos(angle)) * cross @ cross
    return np.array(rotation([rot.get(key) or 0 for key in "xyz"]))


def _moved(body: Net, transform: dict) -> Net:
    """A piece where its step has it: made larger, mirrored, turned, then moved, as ops.transform_shape does."""
    given = transform or {}
    rot = given.get("rot") or {}
    matrix = _turn(rot) if rot else np.eye(3)
    matrix = matrix @ np.diag(np.asarray(given.get("mirror") or [1, 1, 1], "f8"))
    size = given.get("scale") or 1
    about, move = np.asarray(rot.get("origin") or [0, 0, 0], "f8"), np.asarray(given.get("pos") or [0, 0, 0], "f8")
    if np.array_equal(matrix, np.eye(3)) and not move.any() and size == 1:
        return body
    return _through(body, size * matrix, size * (about - matrix @ about + move))


def _through(body: Net, matrix, move) -> Net:
    triangles = body.triangles[:, ::-1] if np.linalg.det(matrix) < 0 else body.triangles
    return Net(body.points @ matrix.T + move, triangles, body.closed)


# -- the tools ------------------------------------------------------------------

def _row(matrix, move) -> np.ndarray:
    return np.column_stack([matrix, move])


def _trim(body, feature):
    normal = np.asarray(feature.params.get("normal", [0, 0, 1]), "f8")
    normal = normal / np.linalg.norm(normal)
    return net.of(net.solid(body).trim_by_plane(normal.tolist(), float(normal @ feature.params.get("origin", [0, 0, 0]))))


def _mirror(body, feature):
    normal = np.asarray(feature.params.get("normal", [1, 0, 0]), "f8")
    normal = normal / np.linalg.norm(normal)
    matrix = np.eye(3) - 2 * np.outer(normal, normal)
    other = _through(body, matrix, 2 * normal * (normal @ feature.params.get("origin", [0, 0, 0])))
    return net.of(net.solid(body) + net.solid(other)) if feature.params.get("combine", True) else other


def _together(body, places: list) -> Net:
    import manifold3d as m3
    first = net.solid(body)
    return net.of(m3.Manifold.batch_boolean([first, *(first.transform(place) for place in places)], m3.OpType.Add))


def _along(body, feature):
    way = np.asarray(feature.params.get("direction", [1, 0, 0]), "f8")
    step = way / np.linalg.norm(way) * float(feature.params.get("spacing", 20))
    return _together(body, [_row(np.eye(3), step * n) for n in range(1, int(feature.params.get("count", 2)))])


def _around(body, feature):
    count, angle = int(feature.params.get("count", 6)), float(feature.params.get("angle", 360))
    each = angle / count if abs(abs(angle) - 360) < 1e-9 else angle / max(count - 1, 1)
    about, places = np.asarray(feature.params.get("origin", [0, 0, 0]), "f8"), []
    x, y, z = np.asarray(feature.params.get("axis", [0, 0, 1]), "f8") / np.linalg.norm(feature.params.get("axis", [0, 0, 1]))
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    for n in range(1, count):
        turn = math.radians(each * n)
        matrix = np.eye(3) + math.sin(turn) * cross + (1 - math.cos(turn)) * cross @ cross
        places.append(_row(matrix, about - matrix @ about))
    return _together(body, places)


def _resize(body, feature):
    factor, about = np.asarray(feature.params["factor"], "f8"), np.asarray(feature.params.get("origin") or [0, 0, 0], "f8")
    return _through(body, np.diag(factor), about - factor * about)


def _lighten(body, feature):
    return net.lighter(body, int(feature.params["triangles"]))


def _mend(body, feature):
    """Close what is open, make pieces that run into each other one, and leave out what is small."""
    import manifold3d as m3
    made = body if body.closed else net.mended(body.points, body.triangles, force=True)[0]
    if not made.closed:
        raise OpError("the openings of this shape could not be closed", hint="Export it again as a solid where it was made.")
    pieces = [(piece, piece.volume()) for piece in net.solid(made).decompose()]
    if len(pieces) == 1:
        return made
    around, hollows = [one for one in pieces if one[1] > 0], [one for one in pieces if one[1] < 0]
    least = float(feature.params.get("crumbs") or 0) / 100 * max((volume for _, volume in around), default=0)
    around, small = [one for one, volume in around if volume >= least], [one for one, volume in around if volume < least]
    whole = m3.Manifold.batch_boolean(around, m3.OpType.Add)
    boxes = [one.bounding_box() for one in small]
    for hollow, _ in hollows:                      # the hollow of a crumb goes with it
        box = hollow.bounding_box()
        if not any(all(b[k] <= box[k] and box[k + 3] <= b[k + 3] for k in range(3)) for b in boxes):
            whole -= _turned(hollow)
    return net.of(whole)


def _turned(piece):
    """A hollow as the solid that fills it."""
    laid = piece.to_mesh64()
    return net._manifold(np.asarray(laid.vert_properties)[:, :3], np.asarray(laid.tri_verts)[:, ::-1])


def _fill(body, _feature):
    pieces = net.solid(body).decompose()
    if all(piece.volume() > 0 for piece in pieces):
        raise InputError("there is no closed hollow in it to fill")
    import manifold3d as m3
    return net.of(m3.Manifold.batch_boolean([piece for piece in pieces if piece.volume() > 0], m3.OpType.Add))


def _one(body, feature) -> Net:
    """Pieces that run into each other made one: a wall of one that lies inside another would stay in the hollow."""
    return _mend(body, feature) if net.crosses(body) else body


def _hollow(body, feature):
    from . import net_hollow
    return net_hollow.hollow(_one(body, feature), float(feature.params.get("wall", 2)), drain=float(feature.params.get("drain") or 0))


def _shell(body, feature):
    from . import net_hollow
    body = _one(body, feature)
    return net_hollow.hollow(body, float(feature.params.get("thickness", 2)), opened=flat_side(body, feature.target))


def flat_side(body: Net, target: dict | None) -> dict:
    """The flat side a click named, by where it is: after a change it is the nearest one that looks the same way."""
    sides, given = net.flats(body), target or {}
    if given.get("fingerprint"):
        centre, normal = given["fingerprint"].get("center"), given["fingerprint"].get("normal")
        same = [side for side in sides if normal is None or side["normal"] @ np.asarray(normal, "f8") > 0.99]
        if same and centre is not None:
            return min(same, key=lambda side: float(np.linalg.norm(side["center"] - centre)))
    elif given.get("selector"):
        from . import geometry
        number = geometry.parse_face_ordinal(given["selector"])
        if number and 2 <= number <= len(sides) + 1:
            return sides[number - 2]
    raise InputError("that is not a flat side of this shape", hint="Pick a flat side, or use Hollow with a drain hole.")


_TOOLS = {"trim": _trim, "mirror": _mirror, "linear_pattern": _along, "circular_pattern": _around, "shell": _shell,
          "resize": _resize, "lighten": _lighten, "mend": _mend, "fill": _fill, "hollow": _hollow}
