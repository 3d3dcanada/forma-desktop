"""B-rep operations on OpenCASCADE shapes.

v1 headline op is push/pull of a planar face along its outward normal, built as
a prism of the face + a boolean (robust on OCCT for planar faces): a positive
distance sweeps the face outward and fuses (grow); a negative distance sweeps it
inward and cuts (shrink). Each op heals the result and is wrapped so an OCCT
failure raises a clean OpError the caller can revert from.
"""
from __future__ import annotations

import math

from OCP.BRep import BRep_Builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.ShapeFix import ShapeFix_Shape
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_ShapeEnum, TopAbs_State
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS_Compound, TopoDS_Face, TopoDS_Shape

from . import catalogue, worker
from .errors import InputError, OpError, OpTimeout  # noqa: F401 — callers read them from here
from .geometry import EdgeInfo, FaceInfo, outward_vec
from .occt import ShapeList, ShapeMap, as_face, tight


def heal(shape: TopoDS_Shape) -> TopoDS_Shape:
    """Best-effort cleanup after an operation: fix topology, then merge coplanar
    faces / coincident edges so booleans don't fragment the model (a box pushed
    out stays a 6-face box rather than accumulating slab seams).

    A repair never changes how much material there is. The kernel's own can: ShapeFix may turn a sealed
    hollow inside out, so that it adds what it should take away, and merging faces may leave a solid that
    the next cut destroys. Such a repair is not taken."""
    return _healed(shape)[0]


def _healed(shape: TopoDS_Shape) -> tuple[TopoDS_Shape, float, bool]:
    """The shape cleaned up, its volume, and whether it is sound. A repair works on a copy, as it may spoil the corners of what it is given."""
    size, sound = volume(shape), _sound(shape)
    for repair in (_merged,) if sound else (_fixed, _merged):
        try:
            made = repair(BRepBuilderAPI_Copy(shape, False, True).Shape())
            if made.IsNull() or _count(made) == _count(shape) and sound:
                continue
            now, good = volume(made), _sound(made) and not _loosened(made, shape)
        except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
            continue
        same = abs(now - size) <= 1e-6 * abs(size) + 1e-6
        if same and (good or not sound) or good and not sound:
            shape, size, sound = made, now, good
    return shape, size, sound


def _loosened(made: TopoDS_Shape, *before: TopoDS_Shape) -> bool:
    """Whether the kernel now takes places for one that lie apart. Merging faces has left a corner that reached 8.7 mm: valid
    by the kernel's own test, as everything near is then the same place, and the next cut pulled other corners onto it."""
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance

    reach = ShapeAnalysis_ShapeTolerance()
    return reach.Tolerance(made, 1) > max(1e-2, *(2 * reach.Tolerance(shape, 1) for shape in before))


def _count(shape: TopoDS_Shape) -> tuple[int, int]:
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE

    counts = []
    for kind in (TopAbs_FACE, TopAbs_EDGE):
        found = ShapeMap()
        TopExp.MapShapes_s(shape, kind, found)
        counts.append(found.Extent())
    return tuple(counts)


def _fixed(shape: TopoDS_Shape) -> TopoDS_Shape:
    fixer = ShapeFix_Shape(shape)
    fixer.Perform()
    return fixer.Shape()


def _merged(shape: TopoDS_Shape) -> TopoDS_Shape:
    unify = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
    unify.Build()
    return unify.Shape()


def _sound(shape: TopoDS_Shape) -> bool:
    return BRepCheck_Analyzer(shape, True, True).IsValid()      # the last one: on every core


def _prism_from_face(face: TopoDS_Face, vec) -> TopoDS_Shape:
    maker = BRepPrimAPI_MakePrism(face, vec)
    if not maker.IsDone():
        raise OpError("prism of face failed")
    return maker.Shape()


def push_pull_planar_face(
    body: TopoDS_Shape,
    target: FaceInfo,
    distance: float,
) -> TopoDS_Shape:
    """Move `target` (a planar face of `body`) by `distance` along its outward
    normal. distance > 0 adds material, distance < 0 removes it.
    """
    if target.normal is None:
        raise OpError("push/pull requires a planar face")
    if abs(distance) < 1e-9:
        return body

    try:
        vec = outward_vec(target, distance)
        slab = _prism_from_face(target.face, vec)
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001 - normalize OCC failures
        raise OpError(f"push/pull prism failed: {exc}") from exc

    return boolean(body, slab, "fuse" if distance >= 0 else "cut")


def fillet_edges(body: TopoDS_Shape, edges: list[EdgeInfo], radius: float, shrink: bool = False, only: bool = False) -> TopoDS_Shape:
    """Round the given edges, and with `only` none that run on from them."""
    return _bevel_apart(body, edges, size=radius, rounded=True, shrink=shrink, only=only)


def chamfer_edges(body: TopoDS_Shape, edges: list[EdgeInfo], distance: float, shrink: bool = False, only: bool = False,
                  size2: float | None = None, angle: float | None = None, side=(0, 0, 1)) -> TopoDS_Shape:
    """Bevel the given edges: the same on both sides, or `size2` or an angle on the one that does not look along `side`."""
    return _bevel_apart(body, edges, size=distance, rounded=False, shrink=shrink, only=only, size2=size2, angle=angle, side=list(side))


def shell(body: TopoDS_Shape, open_faces: list[FaceInfo], thickness: float) -> TopoDS_Shape:
    """Hollow the solid to `thickness`, removing `open_faces` to leave openings."""
    return _apart("hollow", body, open_faces, thickness=thickness)


def pull_faces(body: TopoDS_Shape, faces: list[FaceInfo], distance: float) -> TopoDS_Shape:
    """Pull sides of any kind, and let the sides beside them go on as they run. More than nought adds material."""
    if abs(distance) < 1e-9:
        return body
    try:
        return _apart("pull", body, faces, distance=distance)
    except OpError:
        if not _straight(body, faces, distance):
            raise
    for info in faces:          # a floor that goes through, or a cut deeper than something beside it: a plain bar does it
        body = push_pull_planar_face(body, info, distance)
    return body


def _straight(body: TopoDS_Shape, faces: list[FaceInfo], distance: float) -> bool:
    """Whether a bar is what a pull means here: the sides are flat, and none beside them leans. Outward it would stand on a ledge."""
    import numpy as np

    from . import reshape
    from .geometry import _face_metrics

    if any(info.normal is None for info in faces):
        return False
    around = reshape._Around(body)
    for info in faces:
        for side in around.beside(info.face):
            normal = _face_metrics(side)[3]
            if distance > 0 and (normal is None or abs(np.dot(normal, info.normal)) > 1e-6):
                return False
    return True


def without(body: TopoDS_Shape, faces: list[FaceInfo], whole: bool = False) -> TopoDS_Shape:
    """The part closed over a hole, a round or a bump: over just these sides, or over the whole of it."""
    return _apart("without", body, faces, **({"whole": True} if whole else {}))


def move_corners(body: TopoDS_Shape, at: list, to: list) -> TopoDS_Shape:
    """Corners go from `at` to `to`, and the sides beside them along."""
    return _apart("corners", body, [], at=[list(map(float, one)) for one in at], to=[list(map(float, one)) for one in to])


# -- steps that run in a process of their own ---------------------------------

STEP_S = 12              # what a small part gets; a step that hangs on it is told soon
MANY_FACES = 200         # from here on a cut runs on every core
FACE_S = 0.25            # and what each face adds: a big part may take minutes, and can be stopped


def _apart(step: str, body: TopoDS_Shape, picked: list, **sizes) -> TopoDS_Shape:
    """Run a step where it can do no harm. On some parts these crash the kernel or never end, and the kernel lets no
    other thread run meanwhile: rounding one edge of a plate with a hole in it stopped the whole service for good."""
    limit = max(STEP_S, round(FACE_S * _count(body)[0]))
    try:
        made = worker.call("forma_cad.ops:_step", {"step": step, "brep": worker.write_brep(body),
                                                   "picked": [info.ordinal for info in picked], "sizes": sizes}, limit)
    except (worker.WorkerDied, OpTimeout) as exc:
        how = f"did not finish in {limit} seconds" if isinstance(exc, OpTimeout) else "crashed"
        raise type(exc)(f"the CAD kernel {how} over this step, so nothing was changed",
                        hint="Try another size, or fewer edges or faces at once.") from None
    except worker.JobError as exc:
        raise (InputError if exc.kind == InputError.kind else OpError)(str(exc), hint=exc.hint) from None
    return worker.read_brep(made)


def _bevel_apart(body: TopoDS_Shape, edges: list[EdgeInfo], **sizes) -> TopoDS_Shape:
    try:
        return _apart("bevel", body, edges, **sizes)
    except (worker.WorkerDied, OpTimeout):
        try:
            return _apart("bevel", body, edges, **sizes, trusted=False)
        except OpError:
            pass
        raise


def _step(step: str, brep: bytes, picked: list[int], sizes: dict) -> bytes:
    """The other side of `_apart`."""
    from . import bevel, geometry, hollow, reshape

    make, found = {"bevel": (bevel.bevel, geometry.enumerate_edges), "hollow": (hollow.hollow, geometry.enumerate_faces),
                   "draft": (_draft, geometry.enumerate_faces), "pull": (reshape.pull, geometry.enumerate_faces),
                   "without": (reshape.without, geometry.enumerate_faces), "corners": (reshape.corners, geometry.enumerate_faces)}[step]
    body = worker.read_brep(brep)
    there = {info.ordinal: info for info in found(body)}
    return worker.write_brep(make(body, [there[ordinal] for ordinal in picked], **sizes))


def linear_pattern(
    body: TopoDS_Shape,
    direction: tuple[float, float, float] | list[float],
    count: int,
    spacing: float,
) -> TopoDS_Shape:
    """Repeat `body` `count` times spaced by `spacing` mm along `direction`."""
    if count <= 1 or abs(spacing) < 1e-9:
        return body
    from OCP.gp import gp_Trsf, gp_Vec

    step = _unit(direction, "pattern direction")
    places = []
    for k in range(1, int(count)):
        trsf = gp_Trsf()
        trsf.SetTranslation(gp_Vec(*(float(part) * spacing * k for part in step)))
        places.append(trsf)
    return _repeated(body, places)


def circular_pattern(
    body: TopoDS_Shape,
    origin: tuple[float, float, float] | list[float],
    axis: tuple[float, float, float] | list[float],
    count: int,
    angle: float,
) -> TopoDS_Shape:
    """Repeat `body` `count` times about the line through `origin` along `axis`. All the way round
    (360) the last copy is one step short of the first; over less, it stands at `angle`."""
    if count <= 1:
        return body
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf

    about = gp_Ax1(gp_Pnt(*map(float, origin)), gp_Dir(*(float(part) for part in _unit(axis, "pattern axis"))))
    step = math.radians(angle) / (count if abs(abs(angle) - 360) < 1e-9 else count - 1)
    places = []
    for k in range(1, int(count)):
        trsf = gp_Trsf()
        trsf.SetRotation(about, step * k)
        places.append(trsf)
    return _repeated(body, places)


def _unit(direction, what: str):
    import numpy as np

    d = np.asarray(direction, dtype=float)
    length = float(np.linalg.norm(d))
    if length < 1e-9:
        raise OpError(f"{what} is zero-length")
    return d / length


def _repeated(body: TopoDS_Shape, places: list) -> TopoDS_Shape:
    """The body and a copy of it at each place, as one."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    copies = [BRepBuilderAPI_Transform(body, trsf, True).Shape() for trsf in places]
    result = boolean_all(body, copies, "fuse") if len(copies) > 1 else None
    if result is not None:
        return result
    result = body
    for copy in copies:
        result = boolean(result, copy, "fuse")
    return result


def mirror_shape(
    body: TopoDS_Shape,
    origin: tuple[float, float, float] | list[float],
    normal: tuple[float, float, float] | list[float],
    combine: bool = False,
) -> TopoDS_Shape:
    """Mirror `body` across the plane defined by `origin` and `normal`. If `combine` is True, fuse with original."""
    import numpy as np
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

    n = np.asarray(normal, dtype=float)
    nlen = float(np.linalg.norm(n))
    if nlen < 1e-9:
        raise OpError("mirror normal is zero-length")
    n = n / nlen
    p = np.asarray(origin, dtype=float)

    try:
        trsf = gp_Trsf()
        trsf.SetMirror(gp_Ax2(gp_Pnt(float(p[0]), float(p[1]), float(p[2])), gp_Dir(float(n[0]), float(n[1]), float(n[2]))))
        mirrored = BRepBuilderAPI_Transform(body, trsf, True).Shape()
        if mirrored.IsNull():
            raise OpError("mirror transform produced a null shape")
        return boolean(body, mirrored, "fuse") if combine else heal(mirrored)
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"mirror failed: {exc}") from exc


def draft_faces(
    body: TopoDS_Shape,
    faces: list[FaceInfo],
    pull_dir: tuple[float, float, float] | list[float],
    angle_deg: float,
    origin: tuple[float, float, float] | list[float] = (0, 0, 0),
    normal: tuple[float, float, float] | list[float] = (0, 0, 1),
) -> TopoDS_Shape:
    """Apply draft angle `angle_deg` to `faces` along `pull_dir` relative to neutral plane (`origin`, `normal`)."""
    if abs(angle_deg) < 1e-6 or not faces:
        return body
    pull, plane = _unit(pull_dir, "draft pull direction"), _unit(normal, "draft neutral normal")
    return _apart("draft", body, faces, angle=math.radians(angle_deg), pull=pull.tolist(), origin=list(map(float, origin)),
                  normal=plane.tolist())


def _draft(body: TopoDS_Shape, faces: list[FaceInfo], angle: float, pull: list, origin: list, normal: list) -> TopoDS_Shape:
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    try:
        drafter = BRepOffsetAPI_DraftAngle(body)
        for info in faces:
            drafter.Add(info.face, gp_Dir(*pull), angle, gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)))
        drafter.Build()
        done = drafter.IsDone()
    except Exception as exc:  # noqa: BLE001 — in Python the kernel's errors share no class
        raise OpError(f"draft failed: {exc}") from exc
    if not done:
        raise OpError("draft angle did not complete")
    return heal(drafter.Shape())


def loft_sections(sections: list, ruled: bool = False) -> TopoDS_Shape:
    """Skin across two or more outlines into a solid: polygons, or {plane, profile} as a sketch has them."""
    if len(sections) < 2:
        raise OpError("loft requires at least 2 profile sections")
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.gp import gp_Pnt

    try:
        thru = BRepOffsetAPI_ThruSections(isSolid=True, ruled=bool(ruled))
        for section in sections:
            if isinstance(section, dict):
                from . import templates
                loops = section.get("profiles") or [section.get("profile")]
                if len(loops) != 1:
                    raise OpError("a loft goes from one outline to the next, without holes")
                thru.AddWire(templates.outline_wire(section.get("plane"), loops[0], closed=True).wrapped)
                continue
            if len(section) < 3:
                raise OpError("each loft section must contain at least 3 points")
            poly = BRepBuilderAPI_MakePolygon()
            for pt in section:
                poly.Add(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2])))
            poly.Close()
            thru.AddWire(poly.Wire())
        thru.Build()
        if not thru.IsDone():
            raise OpError("loft thru-sections failed")
        return heal(thru.Shape())
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"loft failed: {exc}") from exc


def sweep_along(profile: dict, path: dict, corner: str = "sharp") -> TopoDS_Shape:
    """Take outlines drawn on one plane along a line drawn on another. Both are as a sketch has them."""
    import build123d as b

    from . import templates
    face = templates.outline_face(profile.get("plane"), profile.get("profiles") or [profile.get("profile")])
    line = templates.outline_wire(path.get("plane"), path.get("profile"), closed=bool(path.get("closed")))
    try:
        made = b.sweep(sections=face, path=line, transition=b.Transition.ROUND if corner == "round" else b.Transition.RIGHT)
        shape = made.wrapped
    except Exception as exc:  # noqa: BLE001 - in Python the kernel's errors share no class
        raise OpError(f"sweep failed: {exc}") from exc
    if shape is None or shape.IsNull() or not made.volume:
        raise OpError("the outline is too wide for the bends of this path")
    return heal(shape)


def sweep_profile(profile: list[list[float]], path: list[list[float]]) -> TopoDS_Shape:
    """Sweep a closed 2D/3D profile along a polyline path into a solid."""
    if len(profile) < 3:
        raise OpError("sweep profile must contain at least 3 points")
    if len(path) < 2:
        raise OpError("sweep path must contain at least 2 points")
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
    from OCP.gp import gp_Pnt

    try:
        poly_prof = BRepBuilderAPI_MakePolygon()
        for pt in profile:
            poly_prof.Add(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2])))
        poly_prof.Close()
        face_prof = BRepBuilderAPI_MakeFace(poly_prof.Wire()).Face()

        poly_path = BRepBuilderAPI_MakePolygon()
        for pt in path:
            poly_path.Add(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2])))
        path_wire = poly_path.Wire()

        pipe = BRepOffsetAPI_MakePipe(path_wire, face_prof)
        pipe.Build()
        if not pipe.IsDone():
            raise OpError("sweep pipe failed")
        return heal(pipe.Shape())
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"sweep failed: {exc}") from exc


# Set when the last boolean had to leave the exact kernel and finish on the mesh one. The service
# reads and clears this per request so the UI can say so — a faceted result looks identical to an
# exact one on screen, right up until it is measured, drawn or printed (WO-71).
LAST_BOOLEAN_DEGRADED: str | None = None


def degraded(how: str) -> None:
    """Say that the shape being built is made of facets now."""
    global LAST_BOOLEAN_DEGRADED
    LAST_BOOLEAN_DEGRADED = f"{how} — this body is faceted, not exact"
    print(f"[garycad] {LAST_BOOLEAN_DEGRADED}")


def take_degraded_notice() -> str | None:
    """Read and clear the degraded-boolean flag."""
    global LAST_BOOLEAN_DEGRADED
    notice, LAST_BOOLEAN_DEGRADED = LAST_BOOLEAN_DEGRADED, None
    return notice


def _has_solid(shape: TopoDS_Shape) -> bool:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    return TopExp_Explorer(shape, TopAbs_SOLID).More()


def volume(shape: TopoDS_Shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    measured = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, measured)
    return measured.Mass()


NUDGE_MM = 1e-4          # far below what any machine can make, and enough to undo a touch the kernel trips over
_NUDGES_MM = (0.0, NUDGE_MM, -NUDGE_MM, 10 * NUDGE_MM, -10 * NUDGE_MM)


def boolean(body: TopoDS_Shape, tool: TopoDS_Shape, mode: str, draft: bool = False) -> TopoDS_Shape:
    """Tinkercad-style combine. mode in {'fuse','cut','common'}. The exact kernel first, with the tool a hair
    aside when the result does not add up; then the Manifold mesh kernel (faceted result). `draft` is for what is
    looked at and thrown away: it must add up, and the mesh kernel is not asked."""
    if mode not in ("fuse", "cut", "common"):
        raise OpError(f"unknown boolean mode {mode!r}")
    doubtful = None
    for shift in _NUDGES_MM:
        try:
            result, fits = _combined(body, [_nudged(tool, shift) if shift else tool], mode, draft)
        except Exception as exc:  # noqa: BLE001 — in Python the kernel's errors share no class
            reason = f"{exc.__class__.__name__}: {exc}"
            continue
        if fits:
            # A cut that removes everything, or a common of bodies that do not touch, is a
            # correct answer with no solid in it. Passed on, it was written as an empty STEP
            # and the reload failed with "STEP produced a null shape: <path>" (2026-10-28).
            if not _has_solid(result):
                raise OpError(f"boolean {mode} left no solid")
            return result
        reason, doubtful = "OCCT's result does not add up", doubtful or result

    # OCCT failed -> labeled mesh-boolean fallback (faceted solid). This is a real downgrade: the
    # result is triangles, not an exact B-rep, so curves come back as flats and the STEP carries
    # that forward. Record it rather than let a degraded solid pass for an exact one.
    try:
        from . import mesh_fallback
        made, size = mesh_fallback.boolean_mesh(body, tool, mode)
        result = heal(made)
        if not abs(volume(result) - size) <= 1e-3 * size + 1e-3:
            raise OpError("its triangles do not make the body they should")
    except Exception as exc:  # noqa: BLE001
        if doubtful is not None and not _closed(body) and _has_solid(doubtful):
            return doubtful          # an import with holes in its skin has no volume to go by
        raise OpError(f"boolean {mode} failed in both OCCT and mesh kernels: {exc}") from exc
    if result is None or result.IsNull():
        raise OpError(f"boolean {mode} produced a null shape")
    degraded(f"the exact kernel could not {mode} these solids ({reason}), so GaryCAD finished the job on the mesh kernel")
    return result


def boolean_all(body: TopoDS_Shape, tools: list, mode: str, draft: bool = False) -> TopoDS_Shape | None:
    """Cut or fuse many tools in one go: a hundred holes in 0.4 s, where one after the other takes 10 s. None when
    the kernel fails at it or the result does not add up; the caller then takes them one at a time."""
    try:
        result, fits = _combined(body, tools, mode, draft)
    except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
        return None
    return result if fits and _has_solid(result) else None


def _combined(body: TopoDS_Shape, tools: list, mode: str, draft: bool = False) -> tuple[TopoDS_Shape, bool]:
    """What the exact kernel makes, and whether it is right. When faces touch without crossing, the kernel can lose the
    outside of a part, or cut a face in the wrong place, and still call the result done and valid. So what a cut leaves
    and what it took must together be the whole; and as both can share one mistake, the mesh kernel must agree."""
    met = None if draft else _met([body, *tools])        # nothing else checks a draft, so there each works it out itself
    result, size, sound = _healed(_exact(mode, [body], tools, met))
    whole = volume(body)
    if mode == "fuse":
        wanted = whole + volume(_exact("cut", tools, [body], met))
    else:
        wanted = whole - volume(_exact("common" if mode == "cut" else "cut", [body], tools, met))
    fits = abs(size - wanted) <= 1e-5 * (whole + abs(wanted)) and not _loosened(result, body, *tools)
    fits = fits and (sound or not all(map(_sound, (body, *tools))))      # an import may be unsound from the start
    return result, fits and (draft or _confirmed(result, body, tools, mode))


def _confirmed(result: TopoDS_Shape, body: TopoDS_Shape, tools: list, mode: str) -> bool:
    """Does the same job on the mesh kernel. The two differ by the thickness of a facet along what was touched. Where it is
    more, one of the two is wrong, or the mesh of a face is: places inside the parts, where the two differ, tell which."""
    from manifold3d import Manifold, OpType

    from .mesh_fallback import manifolds

    solid = _has_solid(result)
    ours, made, *theirs = manifolds([body, result if solid else body, *tools])
    tool = Manifold.batch_boolean(theirs, OpType.Add)
    touched = ours ^ tool
    wanted = {"fuse": lambda: ours + tool, "cut": lambda: ours - tool, "common": lambda: touched}[mode]()
    slack = 0.02 * (touched.surface_area() + 1)
    if not solid:
        return wanted.volume() <= slack
    if abs(made.volume() - wanted.volume()) <= slack:
        return True
    if any(one.is_empty() for one in (ours, *theirs, made)):         # a mesh that is not closed says nothing
        where = [touched.bounding_box()] if not touched.is_empty() else []
    else:
        apart = sorted([*(made - wanted).decompose(), *(wanted - made).decompose()], key=lambda piece: -abs(piece.volume()))
        where = [piece.bounding_box() for piece in apart[:3]]        # of a hollow that sticks out the volume is negative
    return not any(_wrong_inside(box, result, body, tools, mode) for box in where)


def _wrong_inside(box, result: TopoDS_Shape, body: TopoDS_Shape, tools: list, mode: str) -> bool:
    """Whether the result has material where it should not, or none where it should, at some of 150 places in this box."""
    import numpy as np
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt

    low, high = np.array(box[:3]), np.array(box[3:])
    solids, wrong = [body, *tools, result], 0
    inside = [BRepClass3d_SolidClassifier(solid) for solid in solids]
    for place in low + (high - low) * np.random.default_rng(0).random((150, 3)):
        place, states = gp_Pnt(*map(float, place)), []
        for one in inside:
            one.Perform(place, 1e-6)
            states.append(one.State() == TopAbs_State.TopAbs_IN)
        in_body, *in_tools, in_result = states
        should = {"fuse": in_body or any(in_tools), "cut": in_body and not any(in_tools), "common": in_body and any(in_tools)}[mode]
        if in_result != should and all(_off_surface(place, solid) for solid in solids):
            wrong += 1
            if wrong == 3:
                return True
    return False


def _off_surface(place, solid: TopoDS_Shape) -> bool:
    """The kernel now and then calls a place on a surface inside: measure how far off it is."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    faces, skin, builder = ShapeMap(), TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(skin)
    TopExp.MapShapes_s(solid, TopAbs_ShapeEnum.TopAbs_FACE, faces)
    for i in range(1, faces.Extent() + 1):
        builder.Add(skin, faces.FindKey(i))
    far = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(place).Vertex(), skin)
    return far.IsDone() and far.Value() > 1e-3


def _listed(shapes: list) -> ShapeList:
    group = ShapeList()
    for shape in shapes:
        group.Append(shape)
    return group


def _on_every_core(algo, shapes: list) -> None:
    """Half the time for a part with hundreds of faces. A small one is done before the threads have started."""
    if sum(_count(shape)[0] for shape in shapes) >= MANY_FACES:
        algo.SetRunParallel(True)
        algo.SetUseOBB(True)


def _met(shapes: list):
    """Where these shapes meet: most of the work of a cut, and the same for the cut and for the one that checks it.
    None when the kernel cannot tell; each of the two then tries by itself."""
    from OCP.BOPAlgo import BOPAlgo_PaveFiller

    met = BOPAlgo_PaveFiller()
    met.SetArguments(_listed(shapes))
    _on_every_core(met, shapes)
    met.Perform()
    return None if met.HasErrors() else met


def _exact(mode: str, ours: list, theirs: list, met=None) -> TopoDS_Shape:
    algo = {"fuse": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[mode](*([met] if met else []))
    algo.SetArguments(_listed(ours))
    algo.SetTools(_listed(theirs))
    _on_every_core(algo, [*ours, *theirs])
    algo.Build()
    if not algo.IsDone() or algo.Shape().IsNull():
        raise OpError("OCCT returned no usable shape")
    return algo.Shape()


def _nudged(shape: TopoDS_Shape, by: float) -> TopoDS_Shape:
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location

    aside = gp_Trsf()
    aside.SetTranslation(gp_Vec(by, 0.7 * by, 0.3 * by))
    return shape.Moved(TopLoc_Location(aside))


def _closed(shape: TopoDS_Shape) -> bool:
    from OCP.BRep import BRep_Tool

    return BRep_Tool.IsClosed_s(shape)


# ---------------------------------------------------------------------------
# Primitives + transforms (build123d-backed; return raw TopoDS_Shape)
# ---------------------------------------------------------------------------
def split_by_plane(shape: TopoDS_Shape, origin, normal) -> tuple:
    """Cut `shape` in two by an endless plane: (the side the normal points to, the other side). Either is None when nothing
    of the shape is there. `origin` and `normal` are in world coordinates, the frame the viewer picks in.

    The exact kernel does it, so a round hole stays round in both halves. A part made of triangles goes to the mesh
    kernel, which is far quicker at thousands of them and loses nothing."""
    across = sum(float(v) ** 2 for v in normal) ** 0.5
    if across < 1e-9:
        raise OpError("split plane normal is zero-length")
    normal = tuple(float(v) / across for v in normal)
    if not _many_flats(shape):
        for shift in _NUDGES_MM:
            try:
                halves = _halves(shape, [float(o) + shift * n for o, n in zip(origin, normal)], normal)
            except Exception:  # noqa: BLE001 — in Python the kernel's errors share no class
                continue
            if halves:
                return halves
        degraded("the exact kernel could not split this solid, so GaryCAD finished the job on the mesh kernel")
    return _split_mesh(shape, origin, normal)


def trim(shape: TopoDS_Shape, origin, normal) -> TopoDS_Shape:
    """What lies on the side of an endless plane that `normal` points to."""
    kept, gone = split_by_plane(shape, origin, normal)
    if kept is None:
        raise OpError("nothing is left: all of the part is on the side that is cut away", hint="Turn the cut round, or move it into the part.")
    if gone is None:
        raise OpError("the cut does not go through the part", hint="Move it into the part.")
    return kept


def _many_flats(shape: TopoDS_Shape) -> bool:
    """A part of so many faces, all flat, came from a mesh."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    faces = ShapeMap()
    TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
    return faces.Extent() > 300 and all(BRepAdaptor_Surface(as_face(faces.FindKey(i)), False).GetType() == GeomAbs_SurfaceType.GeomAbs_Plane
                                        for i in range(1, faces.Extent() + 1))


def _halves(shape: TopoDS_Shape, origin, normal) -> tuple | None:
    """Both halves by the exact kernel, or None when they are not sound or together not the whole."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.TopLoc import TopLoc_Location

    box = tight(shape)
    middle = [(box[i] + box[i + 3]) / 2 for i in range(3)]
    above = sum((m - o) * n for m, o, n in zip(middle, origin, normal))
    reach = 2 * (sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5 + abs(above)) + 10
    plane = gp_Ax2(gp_Pnt(*(m - above * n for m, n in zip(middle, normal))), gp_Dir(*normal))
    corner = plane.Location()
    for way in (plane.XDirection(), plane.YDirection()):
        corner = gp_Pnt(*(getattr(corner, axis)() - reach / 2 * getattr(way, axis)() for axis in "XYZ"))
    plane.SetLocation(corner)
    half_space = BRepPrimAPI_MakeBox(plane, reach, reach, reach).Shape()
    halves = []
    for mode in ("common", "cut"):
        half, fits = _combined(shape, [half_space], mode)
        if not fits:
            return None
        halves.append(half if _has_solid(half) else None)
    # A sliver on the wrong side is too small for the volumes to tell.
    level = gp_Trsf()
    level.SetTransformation(gp_Ax3(plane))
    above, below = (tight(half.Moved(TopLoc_Location(level))) if half else None for half in halves)
    if above and above[2] < -1e-4 or below and below[5] > 1e-4:
        return None
    return tuple(halves)


def _split_mesh(shape: TopoDS_Shape, origin, n) -> tuple:
    import numpy as np
    import manifold3d as m3

    from . import mesh_fallback

    offset = float(np.dot(np.asarray(origin, dtype=float), n))
    verts, tris = mesh_fallback.shape_to_mesh(shape)
    # float32: manifold3d's binding takes float32 and only converts a plain float64 ndarray as a
    # courtesy — hand it an ndarray SUBCLASS at float64 (a trimesh TrackedArray, say) and it refuses.
    # This call survived on that courtesy; say what we mean instead. See mesh_import._simplify_mesh
    # for the same mistake made where it actually bit.
    man = m3.Manifold(m3.Mesh(
        vert_properties=np.asarray(verts, dtype=np.float32),
        tri_verts=np.asarray(tris, dtype=np.uint32),
    ))
    if man.is_empty():
        raise OpError("split input is not a closed solid")
    pos, neg = man.split_by_plane(list(n), offset)

    out = []
    for half in (pos, neg):
        if half is None or half.is_empty() or half.num_tri() == 0:
            out.append(None)
            continue
        mesh = half.to_mesh()
        hv = np.asarray(mesh.vert_properties, dtype=np.float32).reshape(-1, 3)[:, :3]
        ht = np.asarray(mesh.tri_verts, dtype=np.uint32).reshape(-1, 3)
        out.append(mesh_fallback.mesh_to_shape(hv, ht))
    if out[0] is None and out[1] is None:
        raise OpError("split produced no solids")
    return out[0], out[1]


# The parameters each kernel primitive understands (catalogue.py). Anything else is a caller bug,
# and used to be swallowed: `box{"width": 35}` silently built a 10 mm default cube and returned
# ok:true, so an edit that did nothing looked like an edit that worked. Fail loudly instead
# (WO-60) — a dead button that reports success is worse than an error.
PRIMITIVE_PARAMS: dict[str, set[str]] = {
    kind: {spec.name for spec in schema} for kind, schema in catalogue.PRIMITIVE_PARAMS.items()
    if kind not in ("import", "grommet", "revolve", "sketch", "torpedo", "teardrop", "ogive", "airfoil", "light_bezel")
}


THROUGH_MM = 20_000      # how far a hole "through the whole body" is cut: farther than any part is long


def _hole(sizes: dict):
    """What a hole takes away: its centre on the face at the origin, running down -Z."""
    import build123d as b

    down = (b.Align.CENTER, b.Align.CENTER, b.Align.MAX)
    radius = sizes["diameter"] / 2
    solid = b.Cylinder(radius, sizes["depth"] or THROUGH_MM, align=down)
    if sizes["kind"] == "counterbore":
        solid += b.Cylinder(sizes["cb_diameter"] / 2, sizes["cb_depth"], align=down)
    elif sizes["kind"] == "countersink":
        solid += b.Cone(radius, sizes["cs_diameter"] / 2, sizes["cs_depth"], align=down)
    return solid


def make_primitive(kind: str, params: dict, *, stored: bool = False) -> TopoDS_Shape:
    """Create a primitive solid centred at `params['center']` (default origin).

    kinds: box{size:[x,y,z]}, cylinder{radius,height}, sphere{radius},
           cone{radius1,radius2,height}.
    `stored` params come from a project file: they are built as they always were, unchecked.
    """
    import build123d as b

    if kind not in PRIMITIVE_PARAMS:
        raise InputError(f"unknown primitive {kind!r}")
    if not stored:
        params = catalogue.check_params(kind, params)
    c = params.get("center", [0.0, 0.0, 0.0])
    if kind == "box":
        sx, sy, sz = params.get("size", [10, 10, 10])
        solid = b.Box(sx, sy, sz)
    elif kind == "cylinder":
        solid = b.Cylinder(params.get("radius", 5), params.get("height", 10))
    elif kind == "sphere":
        solid = b.Sphere(params.get("radius", 5))
    elif kind == "cone":
        solid = b.Cone(params.get("radius1", 5), params.get("radius2", 0), params.get("height", 10))
    elif kind == "prism":
        # regular polygon extruded -> "how many sides" is editable
        sides = max(3, int(params.get("sides", 6)))
        radius = params.get("radius", 8)
        height = params.get("height", 10)
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.RegularPolygon(radius=radius, side_count=sides)
            b.extrude(amount=height)
        solid = bp.part
    elif kind == "tube":
        outer = params.get("outer_r", 8)
        inner = min(params.get("inner_r", 5), outer - 0.2)
        height = params.get("height", 10)
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.Circle(outer)
                b.Circle(inner, mode=b.Mode.SUBTRACT)
            b.extrude(amount=height)
        solid = bp.part
    elif kind == "pyramid":
        # Lofted to a real apex VERTEX, not to a tiny top face: a 0.01 mm flat on the tip is a lie
        # the slicer would faithfully print. Square base by default (the studio's pyramid), regular
        # polygon otherwise.
        sides = max(3, int(params.get("sides", 4)))
        sx, sy, sz = params.get("size", [20, 20, 20])
        base = b.Rectangle(sx, sy) if sides == 4 else b.RegularPolygon(radius=max(sx, sy) / 2, side_count=sides)
        solid = b.loft([base.faces()[0], b.Vertex(0, 0, sz)])
    elif kind == "half_sphere":
        # Upper hemisphere, flat face down on the workplane.
        solid = b.Sphere(params.get("radius", 10), arc_size1=0, arc_size2=90)
    elif kind == "torus":
        major = params.get("major_r", 10)
        minor = min(params.get("minor_r", 3), major - 0.1)
        solid = b.Torus(major, minor)
    elif kind == "rounded_box":
        sx, sy, sz = params.get("size", [20, 20, 10])
        rad = min(params.get("radius", 3), min(sx, sy) / 2 - 0.1)
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.RectangleRounded(sx, sy, rad)
            b.extrude(amount=sz)
        solid = bp.part
    elif kind == "slot":
        length = params.get("length", 24)
        width = params.get("width", 10)
        height = params.get("height", 8)
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.SlotOverall(length, width)
            b.extrude(amount=height)
        solid = bp.part
    elif kind == "wedge":
        # right-triangular prism: a ramp. base length x, depth y, rise z.
        sx, sy, sz = params.get("size", [20, 20, 12])
        with b.BuildPart() as bp:
            with b.BuildSketch(b.Plane.XZ):
                with b.BuildLine():
                    b.Polyline((0, 0), (sx, 0), (0, sz), close=True)
                b.make_face()
            b.extrude(amount=sy)
        solid = bp.part
    elif kind == "flap":
        # Parametric mounting tab / flap with rounded corners and centered mounting hole
        length = float(params.get("length", 25.0))
        width = float(params.get("width", 15.0))
        height = float(params.get("height", 3.0))
        hole_d = float(params.get("hole_d", 4.2))
        clearance = float(params.get("clearance", 0.2))
        rad = min(float(params.get("fillet_r", 3.0)), min(length, width) / 2.0 - 0.1)
        effective_hole_r = (hole_d / 2.0) + clearance
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.RectangleRounded(length, width, rad)
                if effective_hole_r > 0:
                    b.Circle(effective_hole_r, mode=b.Mode.SUBTRACT)
            b.extrude(amount=height)
        solid = bp.part
    elif kind == "mounting_hole":
        # Parametric counterbored or clearance mounting hole solid (used for cut-mode)
        r = float(params.get("radius", 2.2)) + float(params.get("clearance", 0.2))
        h = float(params.get("height", 10.0))
        cb_r = float(params.get("cb_radius", 4.5))
        cb_d = float(params.get("cb_depth", 0.0))
        with b.BuildPart() as bp:
            b.Cylinder(r, h)
            if cb_d > 0 and cb_r > r:
                with b.Locations((0, 0, h / 2.0 - cb_d / 2.0)):
                    b.Cylinder(cb_r, cb_d)
        solid = bp.part
    elif kind == "hole":
        solid = _hole(catalogue.hole_sizes(params))
    elif kind == "connector":
        # Straight click-fit tenon / socket for joining two split pieces on a
        # flat seam. A rounded-rectangle post extruded up +Z. Default is the peg
        # (add-mode); tick `socket` to get the mating pocket (use it in cut-mode),
        # grown by `clearance` on every side + a hair deeper so the printed peg
        # slides in with a press fit — clearance is applied on the SOCKET ONLY
        # (never shrink the tenon, or you get a sloppy double-clearance fit).
        # A plain straight post prints on a 45° seam with zero support.
        socket = bool(params.get("socket", False)) or str(params.get("style", "")) == "socket"
        w = float(params.get("width", 10.0))
        d = float(params.get("depth", 8.0))
        h = float(params.get("height", 8.0))
        clr = float(params.get("clearance", 0.2))
        grow = clr if socket else 0.0
        rad = min(float(params.get("fillet_r", 1.5)), (min(w, d) + 2 * grow) / 2.0 - 0.05)
        with b.BuildPart() as bp:
            with b.BuildSketch():
                b.RectangleRounded(w + 2 * grow, d + 2 * grow, max(rad, 0.1))
            b.extrude(amount=h + grow)
        solid = bp.part
    elif kind == "loft":
        sections = params.get("sections", [])
        ruled = bool(params.get("ruled", False))
        if not sections:
            sections = [
                [[-10, -10, 0], [10, -10, 0], [10, 10, 0], [-10, 10, 0]],
                [[-5, -5, 20], [5, -5, 20], [5, 5, 20], [-5, 5, 20]],
            ]
        shape = loft_sections(sections, ruled=ruled)
        return transform_shape(shape, translate=c)
    elif kind == "sweep":
        profile = params.get("profile", [])
        path = params.get("path", [])
        if not profile:
            profile = [[-2, -2, 0], [2, -2, 0], [2, 2, 0], [-2, 2, 0]]
        if not path:
            path = [[0, 0, 0], [0, 0, 15], [10, 0, 25]]
        if isinstance(profile, dict) != isinstance(path, dict):
            raise OpError("sweep needs its profile and its path in one form: both as points, or both on a plane")
        shape = sweep_along(profile, path, params.get("corner", "sharp")) if isinstance(path, dict) else sweep_profile(profile, path)
        return transform_shape(shape, translate=c)
    else:
        raise OpError(f"unknown primitive {kind!r}")
    placed = b.Pos(c[0], c[1], c[2]) * solid
    shape = (placed.part if hasattr(placed, "part") else placed).wrapped
    if shape is None or shape.IsNull():
        raise OpError(f"primitive {kind!r} produced a null shape")
    return shape


def transform_shape(shape: TopoDS_Shape, *, translate=None, rotate=None, scale=None, mirror=None) -> TopoDS_Shape:
    """Apply translate [dx,dy,dz], rotate {axis:[x,y,z], angle_deg, origin?}, and/or
    uniform scale (float) or per-axis mirror via gp_GTransform.
    mirror: [sx, sy, sz] where each is ±1 (e.g. [-1,1,1] flips X)."""

    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform, BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_GTrsf, gp_Pnt, gp_Trsf, gp_Vec

    result = shape
    # A true reflection must use gp_Trsf.SetMirror. Encoding a -1 axis as a
    # generic scale converts every plane on a box into a BSpline surface, which
    # destroys planar face selection and push/pull on mirrored bodies.
    if mirror and len(mirror) == 3:
        if all(abs(abs(float(v)) - 1.0) <= 1e-9 for v in mirror):
            normals = ([1, 0, 0], [0, 1, 0], [0, 0, 1])
            for value, normal in zip(mirror, normals):
                if float(value) >= 0:
                    continue
                trsf = gp_Trsf()
                trsf.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*normal)))
                result = BRepBuilderAPI_Transform(result, trsf, True).Shape()
            # OCCT 7 gave a reflected solid back inside out and OCCT 8 does not: look, rather than know.
            if _has_solid(result) and volume(result) < 0:
                result = result.Reversed()
        elif any(abs(float(v) - 1.0) > 1e-9 for v in mirror):
            # Retain the old general scale path for callers that supplied
            # values other than the documented +/-1 mirror flags.
            gtrsf = gp_GTrsf()
            gtrsf.SetValue(1, 1, mirror[0])
            gtrsf.SetValue(2, 2, mirror[1])
            gtrsf.SetValue(3, 3, mirror[2])
            result = BRepBuilderAPI_GTransform(result, gtrsf, True).Shape()

    # Rotation first (about the part origin), then translation — so position is the
    # final placement regardless of rotation. rotate can be either a single-axis
    # dict {axis, angle_deg} or an Euler dict {x, y, z} in degrees (applied X→Y→Z).
    if rotate:
        if isinstance(rotate, (list, tuple)):
            rotate = dict(zip("xyz", rotate))
        origin = rotate.get("origin", [0, 0, 0])
        rots = []
        if any(k in rotate for k in ("x", "y", "z")):
            for ax, key in (([1, 0, 0], "x"), ([0, 1, 0], "y"), ([0, 0, 1], "z")):
                deg = float(rotate.get(key, 0.0) or 0.0)
                if abs(deg) > 1e-9:
                    rots.append((ax, deg))
        else:
            rots.append((rotate.get("axis", [0, 0, 1]), rotate.get("angle_deg", 0.0)))
        for ax, deg in rots:
            t = gp_Trsf()
            t.SetRotation(gp_Ax1(gp_Pnt(*origin), gp_Dir(ax[0], ax[1], ax[2])), math.radians(deg))
            result = BRepBuilderAPI_Transform(result, t, True).Shape()
    if translate:
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(translate[0], translate[1], translate[2]))
        result = BRepBuilderAPI_Transform(result, t, True).Shape()
    if scale is not None and abs(scale - 1.0) > 1e-9:
        t = gp_Trsf()
        t.SetScaleFactor(scale)
        result = BRepBuilderAPI_Transform(result, t, True).Shape()
    if result.IsNull():
        raise OpError("transform produced a null shape")
    return result
