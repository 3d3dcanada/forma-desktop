"""POST /forma/check: is the part right to print, and do the bodies fit each other?

    checks.run(document, ["walls", "fit"], bodies=["b1", "b2"], clearance=0.2)

Everything but `slice` is answered in the reply. `walls`, `overhang` and `room` look at one body at a time
(printcheck.py). `interference` and `fit` look at pairs, on the exact shapes: overlap is what two
solids share, and a gap is measured between the two faces that look at each other. A pair is measured in a
worker with a time limit, so a shape the kernel chokes on ends as "unknown", never as a pass.

A place is `{body, at, value, note}` with `at` in that body's own frame, like its faces and edges; a place
between two bodies also has `other`."""
from __future__ import annotations

import itertools
import math
import threading
import time
from collections import OrderedDict

import numpy as np

from . import events, kernel, net, printcheck, printers, slicers, stop, worker
from .document import rotation
from .errors import InputError, OpError
from .printcheck import _failed, _mm, _passed, _unknown

bodies, net_steps = kernel.Late("bodies"), kernel.Late("net_steps")

KINDS = ("walls", "overhang", "room", "stand", "fit", "interference", "slice")
OVERLAP_MIN_MM3 = 1e-3      # less than this is the kernel's rounding, not a shared volume
REACH_MM = 5.0              # faces further apart than this are not a fit
WALL_MAX_MM = 50.0
PAIRS_S = 25                # for all the pairs of one request
RUNS_KEPT = 20
_FACING = math.cos(math.radians(30))
_OPPOSED = math.cos(math.radians(10))

_runs: OrderedDict[str, dict] = OrderedDict()   # slice jobs: {done, result}
_lock = threading.Lock()
LOOKING = {"walls": "Looking at the walls", "overhang": "Looking underneath", "room": "Measuring it against the printer",
           "stand": "Looking at what it stands on", "fit": "Looking at the gaps", "interference": "Looking for overlaps"}
OVERHANG_TRIANGLES = 60_000         # of a scan are enough for its undersides, and five times as fast as all
_numbers = itertools.count(1)


def run(document, kinds, chosen=None, *, clearance=None, wall=None, printer=None,
        actor: str = "person") -> dict:
    """The reply of the route: one result for each kind asked, in that order, and `job` when a slice runs."""
    if not isinstance(kinds, list) or not kinds:
        raise InputError("name at least one check", hint=f"kinds is a list of: {', '.join(KINDS)}.")
    for kind in kinds:
        if kind not in KINDS:
            raise InputError(f"there is no check {kind!r}", hint=f"Use: {', '.join(KINDS)}.")
    clearance = printers.CLEARANCE_MM if clearance is None else clearance
    if not math.isfinite(clearance) or not -REACH_MM < clearance < REACH_MM:
        raise InputError(f"a clearance of {clearance:g} mm cannot be checked",
                         hint=f"Give the gap on each side, below {REACH_MM:g} mm.")
    wall = printcheck.WALL_MIN_MM if wall is None else wall
    if not math.isfinite(wall) or not 0 < wall <= WALL_MAX_MM:
        raise InputError(f"a wall of {wall:g} mm cannot be checked", hint=f"Give the least wall, up to {WALL_MAX_MM:g} mm.")
    machine = printers.find(printer)
    taken = _bodies(document, chosen)
    reply: dict = {"ok": True, "results": []}
    if not taken:
        reply["results"] = [{"kind": kind, **_unknown("There is no body to check.")} for kind in kinds]
        return reply
    standing: dict[tuple, object] = {}

    def stands(body, most=net.SCREEN_MAX):
        if (body["id"], most) not in standing:
            standing[body["id"], most] = _standing(document, body, most)
        return standing[body["id"], most]

    alone = {"walls": lambda body: printcheck.scan_walls(document.shape(body), rotation(body["transform"]["rot"]), wall) if body["kind"] == "mesh"
             else printcheck.walls(stands(body), wall, exact=_wall_behind(document, body)),
             "overhang": lambda body: printcheck.overhang(stands(body, OVERHANG_TRIANGLES), exact=_facing_down(document, body)),
             "room": lambda body: printcheck.room(stands(body), machine),
             "stand": lambda body: printcheck.stand(stands(body))}
    pairs = None
    for kind in dict.fromkeys(kinds):
        stop.say(LOOKING.get(kind, "Checking"))
        if kind in alone:
            result = _each(taken, alone[kind])
        elif kind == "slice":
            result, job = _slice(document, taken, stands, machine, actor)
            if job:
                reply["job"] = job
        else:
            if pairs is None:
                pairs = _pairs(document, taken, bool({"fit"} & set(kinds)))
            result = _interference(pairs, taken) if kind == "interference" else _fit(pairs, taken, clearance)
        reply["results"].append({"kind": kind, **result})
    return reply


def _bodies(document, chosen) -> list[dict]:
    """The bodies asked for, or every one that is shown."""
    document.refresh()
    with document.lock:
        now = list(document.bodies)
    if chosen is None:
        return [body for body in now if body.get("visible", True) and not body.get("hole")]
    known = {body["id"]: body for body in now}
    for body_id in chosen:
        if not isinstance(body_id, str) or body_id not in known:
            raise InputError(f"there is no body {body_id!r}", hint=f"The bodies are: {', '.join(known) or 'none'}.")
    return [known[body_id] for body_id in dict.fromkeys(chosen)]


# -- one body at a time -------------------------------------------------------

def _standing(document, body: dict, most: int = net.SCREEN_MAX):
    """`most` is how many triangles of a scanned shape are kept. What is drawn has as many as it has."""
    if body["kind"] == "mesh":
        shape = net.lighter(document.shape(body), most)
        return printcheck.solid_mesh(shape.points, shape.triangles, rotation(body["transform"]["rot"]), sewn=True)
    drawn = bodies.unpack(document.mesh(body["id"], body["rev"], "fine"))
    counts = [face["count"] for face in drawn["header"]["faces"]]
    faces = np.repeat(np.arange(len(counts)), counts)
    # An imported mesh has a face for every triangle. Its walls are then read from the triangles alone.
    return printcheck.solid_mesh(drawn["positions"], drawn["index"], rotation(body["transform"]["rot"]),
                                 faces if len(faces) >= 4 * len(counts) or len(counts) < 500 else None)


def _wall_behind(document, body: dict):
    """What `printcheck.walls` measures a wall with: from a point on the body as it stands, straight into the
    material on the exact shape. None where the point is not clearly on one face."""
    if body["kind"] == "mesh":
        return None                 # its triangles are the exact shape
    turn, reader = np.asarray(rotation(body["transform"]["rot"]), "f8"), {}

    def measure(point) -> float | None:
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
        if not reader:
            kernel.wait()
            reader["shape"] = document.shape(body)
            reader["cutter"] = IntCurvesFace_ShapeIntersector()
            reader["cutter"].Load(reader["shape"], 1e-6)
        at = np.asarray(point, "f8") @ turn
        near = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, at))).Vertex(), reader["shape"])
        if not near.IsDone() or near.NbSolution() != 1:
            return None
        way = _inward(near)
        if way is None:
            return None
        start, cutter = near.PointOnShape2(1), reader["cutter"]
        cutter.Perform(gp_Lin(start, gp_Dir(*way)), 1e-4, 1e6)
        lengths = [cutter.WParameter(i) for i in range(1, cutter.NbPnt() + 1)]
        return min(lengths) if lengths else None
    return measure


def _facing_down(document, body: dict):
    """What `printcheck.overhang` asks of a face that reads as an overhang: how far it points down at some points."""
    if body["kind"] == "mesh":
        return None
    turn, faces = np.asarray(rotation(body["transform"]["rot"]), "f8"), []

    def measure(points, number):
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepLProp import BRepLProp_SLProps
        from OCP.gp import gp_Pnt
        from OCP.ShapeAnalysis import ShapeAnalysis_Surface
        from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
        from OCP.TopExp import TopExp_Explorer
        from .occt import as_face
        if not faces:
            kernel.wait()
            explorer = TopExp_Explorer(document.shape(body), TopAbs_FACE)
            while explorer.More():
                faces.append(as_face(explorer.Current()))
                explorer.Next()
        down, face = np.full(len(points), np.nan), faces[number]
        finder, surface = ShapeAnalysis_Surface(BRep_Tool.Surface_s(face)), BRepAdaptor_Surface(face)
        sign = -1 if face.Orientation() == TopAbs_REVERSED else 1
        for i, point in enumerate(points @ turn):
            spot = finder.ValueOfUV(gp_Pnt(*map(float, point)), 1e-3)
            there = BRepLProp_SLProps(surface, spot.X(), spot.Y(), 1, 1e-6)
            if there.IsNormalDefined():
                out = there.Normal()
                down[i] = -sign * float(turn[2] @ (out.X(), out.Y(), out.Z()))
        return down
    return measure


def _inward(near) -> list[float] | None:
    """The way into the material where a point met a face, from a finished distance."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepExtrema import BRepExtrema_SupportType
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED
    from .occt import as_face
    if near.SupportTypeShape2(1) != BRepExtrema_SupportType.BRepExtrema_IsInFace:
        return None
    face = as_face(near.SupportOnShape2(1))
    found = near.ParOnFaceS2(1)
    surface = BRepLProp_SLProps(BRepAdaptor_Surface(face), *found, 1, 1e-6)
    if not surface.IsNormalDefined():
        return None
    out = surface.Normal()
    sign = 1 if face.Orientation() == TopAbs_REVERSED else -1
    return [sign * out.X(), sign * out.Y(), sign * out.Z()]


def _own_frame(body: dict, result: dict) -> list[dict]:
    """The places of a check, turned back from how the body stands on the bed into its own frame."""
    turn = np.asarray(rotation(body["transform"]["rot"]), "f8")
    return [{"body": body["id"], **place, "at": [round(float(v), 4) for v in np.asarray(place["at"]) @ turn]}
            for place in result["places"]]


def _each(taken: list[dict], check) -> dict:
    found = []
    for body in taken:
        try:
            result = check(body)
        except stop.Stopped:
            raise
        except Exception as exc:    # noqa: BLE001 - a check that breaks has not passed
            result = _unknown(f"It could not be checked: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}.")
        found.append((body, {**result, "places": _own_frame(body, result)}))
    return _together(found)


def _together(found: list[tuple[dict, dict]]) -> dict:
    """One answer for several bodies: the worst verdict, and the words of the bodies that have it."""
    if len(found) == 1:
        return found[0][1]
    verdicts = {result["verdict"] for _body, result in found}
    worst = next(v for v in ("fail", "unknown", "pass") if v in verdicts)
    if worst == "pass":
        words = f"All {len(found)} bodies pass."
    else:
        words = " ".join(f"{body['name']}: {result['summary']}" for body, result in found if result["verdict"] != "pass")
    return {"verdict": worst, "summary": words, "places": [p for _body, result in found for p in result["places"]]}


# -- slicing ------------------------------------------------------------------

def _slice(document, taken, stands, machine, actor) -> tuple[dict, str | None]:
    slicer = slicers.prusa()
    if not slicer:
        return _unknown("PrusaSlicer is not installed, so this was not checked."), None
    if machine["size"] is None:
        return _unknown("Give your printer's size first."), None
    meshes = [(body, stands(body)) for body in taken]
    job = f"slice-{next(_numbers)}"
    with _lock:
        _runs[job] = {"project": document.name, "done": False, "result": None}
        while len(_runs) > RUNS_KEPT:
            _runs.popitem(last=False)

    def say(phase: str, **more):
        events.publish(document.name, "progress", {"job": job, "actor": actor, "label": "Slicing", "phase": phase, **more})

    def work():
        found = []
        for number, (body, mesh) in enumerate(meshes, 1):
            say("start" if number == 1 else "running", note=f"Slicing {body['name']}, {number} of {len(meshes)}")
            try:
                result = printcheck.sliced(mesh, machine, slicer)
            except Exception as exc:    # noqa: BLE001 - the window is waiting for an answer
                result = _unknown(f"It could not be sliced: {exc}")
            found.append((body, {**result, "places": _own_frame(body, result)}))
        result = {"kind": "slice", **_together(found)}
        with _lock:
            if job in _runs:
                _runs[job].update(done=True, result=result)
        say("done", note=result["summary"], result=result)
    threading.Thread(target=work, name=job, daemon=True).start()
    return _unknown("The slicer is at work."), job


def job(project: str, name: str) -> dict:
    """How a slice is getting on: {ok, done, result?}."""
    with _lock:
        found = _runs.get(name)
        if not found or found["project"] != project:
            raise InputError(f"there is no job {name!r}", hint="Ask for the slice check again.")
        return {"ok": True, "done": found["done"], **({"result": found["result"]} if found["done"] else {})}


# -- two bodies ---------------------------------------------------------------

def _pairs(document, taken: list[dict], with_gaps: bool) -> list[dict]:
    """Every two bodies whose boxes come near each other, measured: {a, b, shared, gaps, ...} or {a, b, error}."""
    if len(taken) < 2:
        return []
    kernel.wait()
    until, found = time.monotonic() + PAIRS_S, []
    placed, boxes = {}, {}
    for body in taken:
        try:
            placed[body["id"]] = bodies.place(document.shape(body), body["transform"])
            low, high = _box(placed[body["id"]])
            boxes[body["id"]] = (low, high)
        except OpError as exc:
            placed[body["id"]] = exc
    sent = {}
    for a, b in itertools.combinations(taken, 2):
        broken = next((shape for shape in (placed[a["id"]], placed[b["id"]]) if isinstance(shape, OpError)), None)
        if broken:
            found.append({"a": a, "b": b, "error": str(broken)})
            continue
        (low, high), (low2, high2) = boxes[a["id"]], boxes[b["id"]]
        apart = np.maximum(np.maximum(low - high2, low2 - high), 0.0)
        if np.linalg.norm(apart) > (REACH_MM if with_gaps else 1e-3):
            continue
        if any(isinstance(placed[body["id"]], net.Net) for body in (a, b)):
            try:
                found.append({"a": a, "b": b, **_measure_nets(placed[a["id"]], placed[b["id"]], with_gaps)})
            except OpError as exc:
                found.append({"a": a, "b": b, "error": str(exc)})
            continue
        for body in (a, b):
            if body["id"] not in sent:
                sent[body["id"]] = worker.write_brep(placed[body["id"]])
        left = until - time.monotonic()
        try:
            if left <= 0:
                raise OpError("there was no time left for it")
            measured = worker.call("forma_cad.checks:measure_pair",
                                   {"a": sent[a["id"]], "b": sent[b["id"]], "with_gaps": with_gaps}, left)
            found.append({"a": a, "b": b, **measured})
        except OpError as exc:
            found.append({"a": a, "b": b, "error": str(exc)})
    return found


def _measure_nets(first, second, with_gaps: bool) -> dict:
    """measure_pair for two bodies of which one is made of triangles: the least gap, without the faces it is between."""
    from scipy.spatial import cKDTree
    one, two = (net.solid(shape if isinstance(shape, net.Net) else net_steps._fine(shape)) for shape in (first, second))
    shared = []
    for lump in (one ^ two).decompose():
        if lump.volume() > OVERLAP_MIN_MM3:
            corners = np.asarray(lump.to_mesh64().vert_properties)[:, :3]
            shared.append({"volume": lump.volume(), "at": corners[np.linalg.norm(corners - corners.mean(axis=0), axis=1).argmin()].tolist()})
    if not with_gaps or shared:
        return {"shared": sorted(shared, key=lambda lump: -lump["volume"]), "gaps": []}
    gap = one.min_gap(two, REACH_MM + 1)
    if gap > REACH_MM:
        return {"shared": [], "gaps": []}
    corners, others = (np.asarray(body.to_mesh64().vert_properties)[:, :3] for body in (one, two))
    far, _ = cKDTree(others).query(corners)
    return {"shared": [], "gaps": [{"gap": gap, "at": corners[far.argmin()].tolist(), "held": False, "across": None}]}


def _box(shape):
    box = bodies.box(shape)
    return np.array(box[:3]), np.array(box[3:])


def _names(pair: dict) -> str:
    return f"{pair['a']['name']} and {pair['b']['name']}"


def _unmeasured(pairs: list[dict]) -> str:
    return " ".join(f"{_names(pair)} could not be measured: {pair['error']}." for pair in pairs if "error" in pair)


def _place(pair: dict, at, value, note: str, on: str = "a") -> dict:
    body, other = (pair["a"], pair["b"]) if on == "a" else (pair["b"], pair["a"])
    turn, move = np.asarray(rotation(body["transform"]["rot"]), "f8"), np.asarray(body["transform"]["pos"], "f8")
    return {"body": body["id"], "at": [round(float(v), 4) for v in (np.asarray(at, "f8") - move) @ turn],
            "value": round(float(value), 4), "note": note, "other": other["id"]}


def _interference(pairs: list[dict], taken: list[dict]) -> dict:
    if len(taken) < 2:
        return _passed("There is only one body, so nothing can overlap.")
    places, words = [], []
    for pair in pairs:
        if pair.get("shared"):
            volume = sum(lump["volume"] for lump in pair["shared"])
            words.append(f"{_names(pair)} overlap by {_volume(volume)}.")
            places += [_place(pair, lump["at"], lump["volume"], f"{_volume(lump['volume'])} shared") for lump in pair["shared"]]
    missing = _unmeasured(pairs)
    if places:
        return _failed(" ".join(filter(None, [*words, missing])), places)
    return _unknown(missing) if missing else _passed("No bodies overlap.")


def _volume(value: float) -> str:
    return f"{value:.1f} mm³" if value >= 10 else f"{value:.3g} mm³"


def _fit(pairs: list[dict], taken: list[dict], clearance: float) -> dict:
    """The least gap of each pair against the clearance. Where one body holds the other between two sides,
    only those sides count: a lid may rest on the rim of its box."""
    if len(taken) < 2:
        return _unknown("A fit needs two bodies.")
    failed, passed, unsure = [], [], []
    for pair in pairs:
        if "error" in pair:
            unsure.append(f"{_names(pair)} could not be measured: {pair['error']}.")
            continue
        held = [gap for gap in pair["gaps"] if gap["held"]]
        if not held and any(abs(gap["gap"]) < 1e-4 for gap in pair["gaps"]) and not pair["shared"]:
            unsure.append(f"{_names(pair)} only rest on each other. Neither goes into the other.")
            continue
        least = min(held or pair["gaps"], key=lambda gap: gap["gap"], default=None)
        if least is None and pair["shared"]:
            lump = pair["shared"][0]
            failed.append((f"{_names(pair)} overlap by {_volume(sum(l['volume'] for l in pair['shared']))}.",
                           [_place(pair, lump["at"], 0.0, "They overlap here")]))
        elif least is None:
            unsure.append(f"{_names(pair)} have no faces within {REACH_MM:g} mm that look at each other.")
        elif least["gap"] >= clearance - 1e-4 and (not pair["shared"] or clearance < 0):
            passed.append((f"The gap between {_names(pair)} is {_mm(least['gap'])} mm.",
                           [_place(pair, least["at"], least["gap"], f"{_mm(least['gap'])} mm gap")]))
        else:
            tight = [gap for gap in (held or pair["gaps"]) if gap["gap"] < clearance - 1e-4]
            tight = sorted(tight, key=lambda gap: gap["gap"]) or [least]
            failed.append((_too_tight(pair, least, clearance),
                           [_place(pair, gap["at"], gap["gap"], _gap_note(gap["gap"], clearance)) for gap in tight]))
    if failed:
        return _failed(" ".join([*(words for words, _places in failed), *unsure]), [p for _words, places in failed for p in places])
    if unsure and (not passed or any("error" in pair for pair in pairs)):
        return _unknown(" ".join([*unsure, *(words for words, _places in passed)]))
    if not passed:
        return _unknown(f"No two of these bodies are within {REACH_MM:g} mm of each other.")
    return {"verdict": "pass", "summary": " ".join(f"{words[:-1]}, and {_mm(clearance)} mm was asked for."
                                                   for words, _places in passed),
            "places": [p for _words, places in passed for p in places]}


def _too_tight(pair: dict, least: dict, clearance: float) -> str:
    asked = f"{_mm(clearance)} mm was asked for"
    if least["gap"] < -1e-4:
        volume = sum(lump["volume"] for lump in pair["shared"])
        words = f"{_names(pair)} are {_mm(-least['gap'])} mm too big for each other and share {_volume(volume)}; {asked}."
    elif least["gap"] < 1e-4:
        words = f"{_names(pair)} touch, and {asked}."
    else:
        words = f"The gap between {_names(pair)} is {_mm(least['gap'])} mm, and {asked}."
    across = least.get("across")
    if across is not None and least["gap"] + across >= 2 * clearance - 1e-4:
        words += f" There is room: move one of them {_mm((across - least['gap']) / 2)} mm to the middle."
    return words


def _gap_note(gap: float, clearance: float) -> str:
    if gap < -1e-4:
        return f"{_mm(-gap)} mm too big"
    return f"{_mm(gap)} mm gap, {_mm(clearance)} mm asked" if gap > 1e-4 else "They touch here"


# -- in the worker ------------------------------------------------------------

def measure_pair(a: bytes, b: bytes, with_gaps: bool) -> dict:
    """{shared: [{volume, at}], gaps: [{gap, at, held, across}]} of two bodies where the document has them."""
    first, second = worker.read_brep(a), worker.read_brep(b)
    shared = _shared(first, second)
    return {"shared": shared, "gaps": _gaps(first, second, bool(shared)) if with_gaps else []}


def _shared(first, second) -> list[dict]:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    common = BRepAlgoAPI_Common(first, second)
    if not common.IsDone():
        raise OpError("the CAD kernel could not compare them")
    lumps, explorer = [], TopExp_Explorer(common.Shape(), TopAbs_SOLID)
    while explorer.More():
        solid = explorer.Current()
        explorer.Next()
        properties = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, properties)
        if abs(properties.Mass()) > OVERLAP_MIN_MM3:
            lumps.append({"volume": abs(properties.Mass()), "at": _on(solid)})
    if not lumps and (_goes_into(first, second) or _goes_into(second, first)):
        # The kernel found nothing shared, yet a corner of one lies inside the other.
        raise OpError("the CAD kernel gave two different answers")
    return sorted(lumps, key=lambda lump: -lump["volume"])


def _on(solid) -> list[float]:
    """A point on the solid, in the middle of its largest face. The middle of a ring would be in the air."""
    from OCP.BRepClass3d import BRepClass3d_SolidExplorer
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from .occt import as_face
    largest, size, explorer = None, -1.0, TopExp_Explorer(solid, TopAbs_FACE)
    while explorer.More():
        properties = GProp_GProps()
        BRepGProp.SurfaceProperties_s(explorer.Current(), properties)
        if properties.Mass() > size:
            largest, size = as_face(explorer.Current()), properties.Mass()
        explorer.Next()
    point = gp_Pnt()
    BRepClass3d_SolidExplorer.FindAPointInTheFace_s(largest, point)
    return [point.X(), point.Y(), point.Z()]


def _goes_into(inner, outer) -> bool:
    """Is a corner of `inner` well inside `outer`? Looks at 200 corners at most."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from .occt import ShapeMap
    corners = ShapeMap()
    TopExp.MapShapes_s(inner, TopAbs_VERTEX, corners)
    low, high = _box(outer)
    classifier = BRepClass3d_SolidClassifier(outer)
    step = max(1, corners.Extent() // 200)
    for number in range(1, corners.Extent() + 1, step):
        point = BRep_Tool.Pnt_s(TopoDS.Vertex(corners.FindKey(number)))
        at = np.array([point.X(), point.Y(), point.Z()])
        if np.all(at > low + 0.01) and np.all(at < high - 0.01):
            classifier.Perform(point, 0.01)
            if classifier.State() == TopAbs_IN:
                return True
    return False


class _Skin:
    """A body's triangles with the face each belongs to, and points spread over them."""

    def __init__(self, shape):
        from cad._internal.meshops_printing import Caster
        self.shape = shape
        drawn = bodies.unpack(bodies.mesh(shape, "fine"))
        points, self.index = drawn["positions"].astype("f8"), drawn["index"].reshape(-1, 3)
        self.corners = points[self.index]
        across = np.cross(self.corners[:, 1] - self.corners[:, 0], self.corners[:, 2] - self.corners[:, 0])
        self.area = np.linalg.norm(across, axis=1) / 2
        self.normal = across / np.maximum(2 * self.area, 1e-30)[:, None]
        self.face = np.zeros(len(self.index), int)
        for number, face in enumerate(drawn["header"]["faces"]):
            self.face[face["first"]:face["first"] + face["count"]] = number
        self.caster = Caster(points, self.index)
        self.faces = _faces(shape)

    def spread(self, low, high, count: int = 4000):
        """(points, triangle of each) over the part of the skin inside a box: the middle of every triangle there
        and points at random, more where the triangle is larger."""
        near = np.flatnonzero((self.area > 1e-12) & np.all(self.corners.max(axis=1) >= low, axis=1)
                              & np.all(self.corners.min(axis=1) <= high, axis=1))
        if not len(near):
            return np.empty((0, 3)), near
        chance = np.random.default_rng(1)
        more = chance.choice(near, count, p=self.area[near] / self.area[near].sum())
        u, v = chance.random((2, count))
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        a, b, c = (self.corners[more][:, i] for i in range(3))
        middles = near[:20000]
        points = np.vstack([self.corners[middles].mean(axis=1), a + (b - a) * u[:, None] + (c - a) * v[:, None]])
        triangles = np.concatenate([middles, more])
        inside = np.all((points >= low) & (points <= high), axis=1)
        return points[inside], triangles[inside]


def _faces(shape) -> list:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from .occt import as_face
    found, explorer = [], TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        found.append(as_face(explorer.Current()))
        explorer.Next()
    return found


def _gaps(first, second, overlapping: bool) -> list[dict]:
    """The gap between every two faces that look at each other: a face of one body, a face of the other,
    turned toward each other with nothing between. Negative where the bodies run into each other there.

    Rays find the pairs; the gap itself is measured on the exact faces. `held` says that this body also
    meets the other one in the opposite direction, so this gap decides whether it goes in; `across` is the gap
    on that side."""
    one, two = _Skin(first), _Skin(second)
    (low, high), (low2, high2) = _box(first), _box(second)
    low, high = np.maximum(low, low2) - REACH_MM, np.minimum(high, high2) + REACH_MM
    seen: dict[tuple[int, int], dict] = {}
    for a, b, swapped in ((one, two, False), (two, one, True)):
        points, triangles = a.spread(low, high)
        if not len(points):
            continue
        away = a.normal[triangles]
        for sense in ((1, -1) if overlapping else (1,)):
            ray = away * sense
            distance, hit = b.caster.first(points - ray * 1e-4, ray, REACH_MM)
            found = np.flatnonzero(hit >= 0)
            found = found[np.einsum("ij,ij->i", b.normal[hit[found]], away[found]) < -_FACING]
            if sense > 0 and len(found):
                # Not through the body's own material: something else of it stands between.
                blocked, own = a.caster.first(points[found] + ray[found] * 1e-3, ray[found], REACH_MM)
                found = found[(own < 0) | (blocked + 1e-3 > distance[found] - 1e-3)]
            for i in found:
                mine, its = int(a.face[triangles[i]]), int(b.face[hit[i]])
                key = (its, mine) if swapped else (mine, its)
                gap = sense * max(float(distance[i]) - 1e-4, 0.0)
                pair = seen.setdefault(key, {"samples": [], "ways": []})
                point = points[i] + ray[i] * abs(gap) if swapped else points[i]
                pair["samples"].append((gap, point))
                pair["ways"].append(-away[i] if swapped else away[i])
    if not seen:
        return []
    if overlapping:
        _keep_nearest(seen)
    every = np.array([way for pair in seen.values() for way in pair["ways"]])
    sizes = np.array([gap for pair in seen.values() for gap, _point in pair["samples"]])
    gaps = []
    for (mine, its), pair in seen.items():
        gap, at = _exact(one.faces[mine], two.faces[its], pair["samples"])
        ways = np.array(pair["ways"])
        tightest = ways[int(np.argmin([size for size, _point in pair["samples"]]))]
        opposite = sizes[every @ tightest < -_OPPOSED]
        gaps.append({"gap": gap, "at": at, "across": float(opposite.min()) if len(opposite) else None,
                     "held": bool((ways[::max(1, len(ways) // 200)] @ every.T < -_OPPOSED).any())})
    return sorted(gaps, key=lambda gap: gap["gap"])


def _keep_nearest(seen: dict) -> None:
    """Where bodies overlap a ray goes both ways and can find the far side of a wall. For each face keep the
    readings that belong to its nearest partner in that direction."""
    for key, pair in list(seen.items()):
        nearest = min(abs(gap) for gap, _point in pair["samples"])
        way = np.mean(pair["ways"], axis=0)
        for other, against in seen.items():
            if other != key and (other[0] == key[0] or other[1] == key[1]) and np.dot(np.mean(against["ways"], axis=0), way) > 0.5 \
                    and min(abs(gap) for gap, _point in against["samples"]) < nearest - 1e-3 \
                    and min(gap for gap, _point in pair["samples"]) < 0:
                del seen[key]
                break


def _exact(face, other, samples) -> tuple[float, list[float]]:
    """The least gap between two faces, and where on the first."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    def between(a, b):
        found = BRepExtrema_DistShapeShape(a, b)
        if not found.IsDone() or not found.NbSolution():
            return None
        return found.Value(), found.PointOnShape1(1), found.PointOnShape2(1)
    samples = sorted(samples, key=lambda one: one[0])
    gap, at = samples[0]
    if gap > 0:
        # Neither face crosses the other here, so the kernel's own least distance is the gap.
        found = between(face, other)
        if found:
            middle = min(samples, key=lambda one: abs(one[0] - found[0]))
            return found[0], [float(v) for v in middle[1]]
        return gap, [float(v) for v in at]
    best = None
    for gap, at in samples[:5]:
        near = between(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, at))).Vertex(), face)
        across = near and between(BRepBuilderAPI_MakeVertex(near[2]).Vertex(), other)
        if across and (best is None or across[0] > best[0]):
            best = (across[0], [near[2].X(), near[2].Y(), near[2].Z()])
    return (0.0 - best[0], best[1]) if best else (gap, [float(v) for v in at])
