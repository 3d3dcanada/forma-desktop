"""Parametric part templates — real engineered parts, not just primitives.

grommet() builds a standard rubber/TPU grommet (a.k.a. cable plug): a revolved
"spool" cross-section that snaps into a panel hole, plus optional internal
reinforcement ribs that grip/strain-relieve whatever passes through the bore.

Grommet anatomy (industry-standard 4 dimensions):
  ID  inner / bore diameter   -- the usable opening (cable, fuel line, etc.)
  OD  outer / flange diameter -- the visible flange footprint
  GD  groove diameter         -- = the panel HOLE size the grommet seats in
  GW  groove width            -- = the PANEL THICKNESS it grips
  flange_thickness            -- thickness of each flange lip
Overall height H = 2*flange_thickness + GW.

Reinforcement ribs: N circumferential triangular ribs protruding inward from the
bore wall (evenly spaced along the height) — these are the "lines in the center"
that reinforce the pass-through while the thin body still flexes. rib_count is
parametric (0 = plain bore).

Defaults are a realistic small marine grommet (~0.5 in flange) in millimetres.
"""
from __future__ import annotations

import math
import build123d as b

from .catalogue import GROMMET_PARAMS, PARAMETRIC_CATALOG, PARAMETRIC_SCHEMAS  # noqa: F401 — the studio reads these here
from .errors import OpError


def grommet(
    *,
    id: float = 23.0,           # bore diameter (through-hole)
    od: float = 38.0,           # outer flange diameter (visible face)
    od_inner: float = 35.0,     # inner flange diameter (inside of unit)
    gd: float = 30.0,           # neck diameter (panel hole)
    gw: float = 6.0,            # neck length (panel thickness)
    flange_thickness: float = 3.0,
    rib_count: int = 0,
    rib_height: float = 0.8,    # how far each rib protrudes into the bore
    rib_width: float = 1.2,     # axial width of each rib
    web_count: int = 3,         # half-spokes from centre to bore wall (0=open, 3=peace-sign)
    web_width: float = 1.2,     # width of each spoke
    web_thickness: float = 1.0, # axial thickness of each spoke
    cap_bottom: int = 0,        # 1 = solid disc closing the outer end
    cap_top: int = 0,           # 1 = solid disc closing the inner end
    cap_thickness: float = 1.5, # thickness of an end cap
):
    """Return a revolved grommet TopoDS_Shape. Raises OpError on bad dimensions.

    The bore is hollow by default. Options to fill it:
    - `web_count`: straight strands clear across the bore at mid-height, evenly
      angled. web_count=1 is a single bar through the centre; web_count=2 is a
      "+" (cross); higher counts add more bars. The bore stays mostly hollow.
    - `cap_bottom` / `cap_top` (0 or 1): a solid disc that completely closes that
      end of the bore — an "end stop" on one or both ends.
    """
    id_r, od_r, od_inner_r, gd_r = id / 2.0, od / 2.0, od_inner / 2.0, gd / 2.0
    if not (0 < id_r < gd_r < od_inner_r <= od_r):
        raise OpError("need 0 < ID < GD < OD_inner <= OD")
    if gw <= 0 or flange_thickness <= 0:
        raise OpError("neck length and flange thickness must be > 0")

    H = 2 * flange_thickness + gw

    # Outer boundary of the half cross-section (r, z), counter-clockwise from the
    # outer (flat) face up through the neck and back down the inner flange.
    # od_r = outer flange (larger, flat visible face)
    # od_inner_r = inner flange (smaller, inside-of-unit face)
    outer = [
        (id_r,       0.0),
        (od_r,       0.0),
        (od_r,       flange_thickness),
        (gd_r,       flange_thickness),
        (gd_r,       flange_thickness + gw),
        (od_inner_r, flange_thickness + gw),
        (od_inner_r, H),
        (id_r,       H),
    ]

    # Inner bore wall, descending from z=H to z=0, with rib_count inward triangular
    # ribs. Each rib dips the radius from id_r to id_r-rib_height across rib_width.
    inner: list[tuple[float, float]] = []
    if rib_count > 0 and rib_height > 0 and id_r - rib_height > 0.2:
        zs = [H * (k + 1) / (rib_count + 1) for k in range(rib_count)]
        for zc in reversed(zs):  # descending z
            inner.append((id_r, zc + rib_width / 2))
            inner.append((id_r - rib_height, zc))
            inner.append((id_r, zc - rib_width / 2))

    pts3d = [(r, 0.0, z) for (r, z) in outer] + [(r, 0.0, z) for (r, z) in inner]
    try:
        wire = b.Polyline(*pts3d, close=True)
        face = b.make_face(wire)
        solid = b.revolve(face, axis=b.Axis.Z, revolution_arc=360)
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"grommet revolve failed: {exc}") from exc

    part = solid.part if hasattr(solid, "part") else solid

    # fingers: half-spokes from the bore centre to the bore wall, evenly spaced
    # angularly. web_count=3 → a Y / peace-sign shape when viewed end-on.
    # Each spoke is a box whose long axis points at ang_deg; the box CENTER is
    # placed halfway along the spoke (id_r/2 from bore axis), so one end sits
    # at the bore centre and the other at the bore wall.
    if web_count and web_count > 0 and web_width > 0 and web_thickness > 0:
        try:
            for k in range(web_count):
                ang_deg = 360.0 * k / web_count  # 0, 120, 240 for N=3
                ang_rad = math.radians(ang_deg)
                cx = (id_r / 2) * math.cos(ang_rad)
                cy = (id_r / 2) * math.sin(ang_rad)
                bar = (b.Pos(cx, cy, H / 2)
                       * b.Rot(0, 0, ang_deg)
                       * b.Box(id_r, web_width, web_thickness))
                part = part + bar
        except Exception as exc:  # noqa: BLE001
            raise OpError(f"grommet fingers failed: {exc}") from exc

    # end caps: a solid disc that fully closes one or both ends of the bore.
    if cap_thickness > 0 and (cap_bottom or cap_top):
        ct = min(cap_thickness, H)
        try:
            if cap_bottom:
                part = part + b.Pos(0, 0, ct / 2) * b.Cylinder(id_r, ct)
            if cap_top:
                part = part + b.Pos(0, 0, H - ct / 2) * b.Cylinder(id_r, ct)
        except Exception as exc:  # noqa: BLE001
            raise OpError(f"grommet end cap failed: {exc}") from exc

    shape = part.wrapped
    if shape is None or shape.IsNull():
        raise OpError("grommet produced a null shape")
    return shape


def make_sketch_solid(params: dict):
    """Build a solid from a freehand 2D profile or sketch shape drawn in the app.

    params: {
        plane: 'XY'|'XZ'|'YZ' or dict {origin: [x,y,z], normal: [nx,ny,nz]},
        profile: [[x,y],...] or [["L", x, y], ["A", xm, ym, x, y], ...],
        profiles: [profile, profile, ...]   several closed loops; see _sketch_solid_from_loops
        op: 'extrude'|'revolve',
        amount: mm,
        angle: deg,
        until: {origin, normal}   what an extrusion ends at; the side the normal points to stays
    }.
    """
    if params.get("until") and params.get("op", "extrude") == "extrude":
        from . import ops
        kept, _ = ops.split_by_plane(make_sketch_solid({key: value for key, value in params.items() if key != "until"}), params["until"]["origin"], params["until"]["normal"])
        if kept is None:
            raise OpError("the drawing lies past the side it should end at", hint="Choose a side on the way the pull goes.")
        return kept
    if params.get("profiles") is not None:
        return _sketch_solid_from_loops(params, params["profiles"])
    profile = params.get("profile") or []
    if len(profile) < 2:
        raise OpError("sketch needs at least 2 points/segments")

    def _parse_item(item):
        if not isinstance(item, (list, tuple)) or len(item) == 0:
            raise OpError(f"invalid sketch item: {item}")
        if isinstance(item[0], str):
            tag = item[0].upper()
            coords = [float(v) for v in item[1:]]
        else:
            tag = "L"
            coords = [float(v) for v in item]
        return tag, coords

    items = [_parse_item(p) for p in profile]

    # Defensive close-up: a click that just missed the start marker can leave a
    # near-coincident stray point, which builds a degenerate/self-touching face
    # ("Finish corrupts the shape"). Drop consecutive line points that land on
    # the same spot, and a trailing line point sitting on the start point (the
    # auto-close below re-adds the closing segment cleanly). EPS < the 0.5 mm
    # sketch grid so genuinely distinct points are never merged.
    _EPS = 0.05

    def _end_xy(entry):
        tag, coords = entry
        return (coords[-2], coords[-1])

    if items:
        deduped = [items[0]]
        for entry in items[1:]:
            if entry[0] == "L":
                px, py = _end_xy(deduped[-1])
                x, y = _end_xy(entry)
                if math.hypot(x - px, y - py) < _EPS:
                    continue
            deduped.append(entry)
        if len(deduped) > 2 and deduped[-1][0] == "L":
            fx, fy = _end_xy(deduped[0])
            lx, ly = _end_xy(deduped[-1])
            if math.hypot(lx - fx, ly - fy) < _EPS:
                deduped.pop()
        items = deduped

    op = params.get("op", "extrude")

    if op == "revolve":
        for tag, coords in items:
            if tag == "L":
                if coords[0] < 0:
                    raise OpError("revolve profile x (radius) must be >= 0")
            elif tag == "A":
                if coords[0] < 0 or coords[2] < 0:
                    raise OpError("revolve profile x (radius) must be >= 0")

        try:
            with b.BuildLine() as bl:
                first_tag, first_c = items[0]
                curr = (first_c[0], 0.0, first_c[1])
                start_pt = curr
                for tag, coords in items[1:]:
                    if tag == "L":
                        nxt = (coords[0], 0.0, coords[1])
                        b.Line(curr, nxt)
                        curr = nxt
                    elif tag == "A":
                        mid = (coords[0], 0.0, coords[1])
                        nxt = (coords[2], 0.0, coords[3])
                        b.ThreePointArc(curr, mid, nxt)
                        curr = nxt
                if curr != start_pt:
                    b.Line(curr, start_pt)
            wire = bl.line
            face = b.make_face(wire)
            solid = b.revolve(face, axis=b.Axis.Z, revolution_arc=float(params.get("angle", 360.0)))
        except Exception as exc:  # noqa: BLE001
            raise OpError(f"sketch revolve failed: {exc}") from exc
        part = solid.part if hasattr(solid, "part") else solid
        shape = part.wrapped
    else:
        amount = float(params.get("amount", 10.0))
        plane = _sketch_plane(params.get("plane") or "XY")

        try:
            with b.BuildPart() as bp:
                with b.BuildSketch(plane):
                    with b.BuildLine():
                        first_tag, first_c = items[0]
                        curr = (first_c[0], first_c[1])
                        start_pt = curr
                        for tag, coords in items[1:]:
                            if tag == "L":
                                nxt = (coords[0], coords[1])
                                b.Line(curr, nxt)
                                curr = nxt
                            elif tag == "A":
                                mid = (coords[0], coords[1])
                                nxt = (coords[2], coords[3])
                                b.ThreePointArc(curr, mid, nxt)
                                curr = nxt
                        if curr != start_pt:
                            b.Line(curr, start_pt)
                    b.make_face()
                b.extrude(amount=amount)
            shape = bp.part.wrapped
        except Exception as exc:  # noqa: BLE001
            raise OpError(f"sketch extrude failed (is the outline closed & non-crossing?): {exc}") from exc

    if shape is None or shape.IsNull():
        raise OpError("sketch produced a null shape")
    return shape


def _sketch_plane(plane_spec):
    """The build123d Plane for a sketch's `plane` param: a name or {origin, normal[, xdir]}."""
    if isinstance(plane_spec, dict):
        orig = plane_spec.get("origin", [0, 0, 0])
        z_dir = plane_spec.get("normal", [0, 0, 1])
        x_dir = plane_spec.get("xdir")
        if x_dir:
            return b.Plane(origin=orig, z_dir=z_dir, x_dir=x_dir)
        return b.Plane(origin=orig, z_dir=z_dir)
    if isinstance(plane_spec, str):
        return {"XY": b.Plane.XY, "XZ": b.Plane.XZ, "YZ": b.Plane.YZ}.get(plane_spec.upper(), b.Plane.XY)
    return b.Plane.XY


# ---------------------------------------------------------------------------
# Several loops in one sketch (written clean room from a list of behaviour): a plate
# with a slot and two holes is ONE sketch, not four booleans. Loops nest by containment:
# even depth is material, odd depth is a hole, so outer > hole > island > island-hole works to
# any depth, and loops that do not touch become separate solids.
# ---------------------------------------------------------------------------
_SKETCH_EPS = 0.05      # same merge distance as the single-profile path (under the 0.5 mm grid)
_AREA_EPS = 1e-6


def _sketch_loop_items(profile, index: int):
    """Parse one loop in the app's profile format ([[x, y], ...] or ["L", x, y] / ["A", xm, ym, x, y]
    commands) into (tag, coords) items, dropping repeated points the way the single-profile path does."""
    if not isinstance(profile, (list, tuple)):
        raise OpError(f"sketch loop {index} must be a list of points or commands")
    items = []
    for item in profile:
        if not isinstance(item, (list, tuple)) or len(item) == 0:
            raise OpError(f"invalid sketch item in loop {index}: {item}")
        if isinstance(item[0], str):
            tag, coords = item[0].upper(), [float(v) for v in item[1:]]
        else:
            tag, coords = "L", [float(v) for v in item]
        if (tag == "L" and len(coords) != 2) or (tag == "A" and len(coords) != 4) or tag not in ("L", "A"):
            raise OpError(f"invalid sketch item in loop {index}: {item}")
        items.append((tag, coords))

    def end_xy(entry):
        return entry[1][-2], entry[1][-1]

    deduped = []
    for entry in items:
        if deduped and entry[0] == "L":
            (x, y), (px, py) = end_xy(entry), end_xy(deduped[-1])
            if math.hypot(x - px, y - py) < _SKETCH_EPS:
                continue
        deduped.append(entry)
    if len(deduped) > 2 and deduped[-1][0] == "L":
        (fx, fy), (lx, ly) = end_xy(deduped[0]), end_xy(deduped[-1])
        if math.hypot(lx - fx, ly - fy) < _SKETCH_EPS:
            deduped.pop()
    return deduped


def _draw_loop(items, closed=True):
    """Emit one loop's edges into the active BuildLine, closing back to its start. All at once: one by one the builder
    joins each to those before it, and a drawing of a thousand pieces took a minute."""
    first = items[0][1]
    curr = start = (first[-2], first[-1])
    edges = []
    for tag, coords in items[1:]:
        nxt = (coords[-2], coords[-1])
        edges.append(b.Edge.make_line(curr, nxt) if tag == "L" else b.Edge.make_three_point_arc(curr, (coords[0], coords[1]), nxt))
        curr = nxt
    if closed and curr != start:
        edges.append(b.Edge.make_line(curr, start))
    b.insert(edges[1:] + edges[:1])     # the builder begins with the last one, and the sides of a part are named in the order they are drawn in


def _loop_face(items):
    """A standalone planar face for one loop (XY, z=0), used only to classify nesting."""
    with b.BuildSketch(b.Plane.XY) as sk:
        with b.BuildLine():
            _draw_loop(items)
        b.make_face()
    faces = sk.sketch.faces()
    return faces[0] if faces else None


def _common_area(face_a, face_b) -> float:
    common = face_a.intersect(face_b)
    if common is None:
        return 0.0
    return sum(f.area for f in common.faces()) if hasattr(common, "faces") else 0.0


def _nested(loops):
    """([(number, items, face, area)], how deep each lies in the others, the order to draw them in)."""
    if not isinstance(loops, (list, tuple)) or not loops:
        raise OpError("sketch profiles must be a non-empty list of closed loops")
    parsed = [_sketch_loop_items(loop, i) for i, loop in enumerate(loops, 1)]
    for i, items in enumerate(parsed, 1):
        if len(items) < (2 if any(tag == "A" for tag, _ in items) else 3):
            raise OpError(f"sketch loop {i} is open: a closed loop needs at least 3 points (or an arc)")

    # Loops with no area (collinear points, a zero-size click) build nothing and are dropped;
    # a sketch made only of those has nothing to extrude.
    faces = []
    for i, items in enumerate(parsed, 1):
        try:
            face = _loop_face(items)
        except Exception:  # noqa: BLE001 - a loop OCCT cannot face is degenerate for our purposes
            face = None
        area = face.area if face is not None else 0.0
        if area < _AREA_EPS:
            continue
        faces.append((i, items, face, area))
    if not faces:
        raise OpError("sketch has no area: every loop is degenerate")

    # Nesting depth = how many other loops contain this one. Partial overlaps are a
    # drawing error, not a boolean to guess at.
    depth, boxes = [0] * len(faces), [face.bounding_box() for _, _, face, _ in faces]
    for a in range(len(faces)):
        for c in range(a + 1, len(faces)):
            ia, _, face_a, area_a = faces[a]
            ic, _, face_c, area_c = faces[c]
            tol = 1e-6 * max(area_a, area_c) + 1e-9
            if any(tuple(one.max)[k] < tuple(two.min)[k] for one, two in ((boxes[a], boxes[c]), (boxes[c], boxes[a])) for k in (0, 1)):
                continue            # beside each other: nothing to work out
            common = _common_area(face_a, face_c)
            if common <= tol:
                continue
            if abs(common - area_c) <= tol:
                depth[c] += 1
            elif abs(common - area_a) <= tol:
                depth[a] += 1
            else:
                raise OpError(f"sketch loops {ia} and {ic} overlap; loops must nest inside each other or stay apart")
    return faces, depth, sorted(range(len(faces)), key=lambda k: depth[k])


def outline_face(plane, loops):
    """The flat face that outlines enclose on a plane, with what lies inside another one as a hole."""
    faces, depth, order = _nested(loops)
    with b.BuildSketch(_sketch_plane(plane or "XY")) as drawn:
        _fill(faces, depth, order)
    return drawn.sketch


def _fill(faces, depth, order):
    """Into the active BuildSketch, from the outside in. What lies as deep goes in together, which is much quicker. Holes
    come out in another order that way, and the sides of a part are named by it: so only where there are very many."""
    for deep in range(max(depth) + 1):
        level = [faces[k][2] for k in order if depth[k] == deep]
        if deep % 2 == 0:
            b.insert(level if deep else level[1:] + level[:1])
        else:
            for some in [level] if len(level) > 24 else [[face] for face in level]:
                b.insert(some, mode=b.Mode.SUBTRACT)


def outline_wire(plane, profile, closed: bool):
    """One outline on a plane as a line to follow. An open one ends where its last piece does."""
    items = _sketch_loop_items(profile, 1)
    if len(items) < 2 or (closed and len(items) < 3 and items[-1][0] == "L"):
        raise OpError("this outline needs more than one point")
    with b.BuildLine(_sketch_plane(plane or "XY")) as drawn:
        _draw_loop(items, closed)
    return b.Wire(drawn.line.edges())      # drawn.wire() would be in the coordinates of the sheet


def _sketch_solid_from_loops(params: dict, loops):
    faces, depth, order = _nested(loops)

    op = params.get("op", "extrude")
    if op == "revolve":
        for _, items, _, _ in faces:
            for _, coords in items:
                if any(x < 0 for x in coords[0::2]):
                    raise OpError("revolve profile x (radius) must be >= 0")
        plane = b.Plane.XZ
    else:
        plane = _sketch_plane(params.get("plane") or "XY")

    try:
        with b.BuildPart() as bp:
            with b.BuildSketch(plane):
                _fill(faces, depth, order)
            if op == "revolve":
                b.revolve(axis=b.Axis.Z, revolution_arc=float(params.get("angle", 360.0)))
            else:
                b.extrude(amount=float(params.get("amount", 10.0)))
        shape = bp.part.wrapped
    except OpError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"sketch {op} failed (are the loops closed & non-crossing?): {exc}") from exc
    if shape is None or shape.IsNull():
        raise OpError("sketch produced a null shape")
    return shape


def revolve_profile(*, points=None, angle: float = 360.0):
    """Revolve an editable (r, z) profile about the Z axis — lathe-style parts
    without freehand sketching. `points` is a list of [r, z]; r must be >= 0.
    Default is a simple stepped bobbin so the feature is never empty."""
    pts = points or [[3, 0], [8, 0], [8, 4], [4, 4], [4, 12], [8, 12], [8, 16], [3, 16]]
    if len(pts) < 3:
        raise OpError("revolve profile needs at least 3 points")
    if any(p[0] < 0 for p in pts):
        raise OpError("revolve profile radii (r) must be >= 0")
    pts3d = [(float(r), 0.0, float(z)) for (r, z) in pts]
    try:
        wire = b.Polyline(*pts3d, close=True)
        face = b.make_face(wire)
        solid = b.revolve(face, axis=b.Axis.Z, revolution_arc=float(angle))
    except Exception as exc:  # noqa: BLE001
        raise OpError(f"revolve failed: {exc}") from exc
    part = solid.part if hasattr(solid, "part") else solid
    shape = part.wrapped
    if shape is None or shape.IsNull():
        raise OpError("revolve produced a null shape")
    return shape




# ---------------------------------------------------------------------------
# WO-39 — parametric streamlined shapes (torpedo / teardrop / ogive / airfoil).
# Analytic profiles fed through the existing hardened sketch pipeline
# (make_sketch_solid revolve/extrude) — watertight, editable, printable.
# ---------------------------------------------------------------------------

def _nose_ellipse_items(r_max: float, z_start: float, z_tip: float, samples: int = 14):
    """Sampled quarter-ellipse meridian from (r_max, z_start) to the axis at
    (0, z_tip), tangent-vertical at the joint — a rounded nose for revolves."""
    items = []
    span = z_tip - z_start
    for k in range(1, samples + 1):
        t = (math.pi / 2) * (k / samples)
        items.append(["L", r_max * math.cos(t), z_start + span * math.sin(t)])
    return items


def torpedo(*, length: float = 60.0, max_diameter: float = 20.0,
            nose_fraction: float = 0.3, tail_fraction: float = 0.3,
            tail_diameter: float = 0.0):
    """Revolved capsule: tapered tail -> cylindrical mid -> rounded nose.
    tail_diameter 0 = pointed tail, >0 = truncated flat tail."""
    if length <= 0 or max_diameter <= 0:
        raise OpError("torpedo needs length > 0 and max_diameter > 0")
    if not (0.05 <= nose_fraction <= 0.5) or not (0.0 <= tail_fraction <= 0.5):
        raise OpError("nose_fraction must be 0.05-0.5 and tail_fraction 0-0.5")
    if not (0 <= tail_diameter < max_diameter):
        raise OpError("need 0 <= tail_diameter < max_diameter")
    r_max, tail_r = max_diameter / 2.0, tail_diameter / 2.0
    nose_len, tail_len = nose_fraction * length, tail_fraction * length
    items = [["L", 0.0, 0.0], ["L", tail_r, 0.0],
             ["L", r_max, tail_len], ["L", r_max, length - nose_len],
             *_nose_ellipse_items(r_max, length - nose_len, length),
             ["L", 0.0, length]]
    return make_sketch_solid({"op": "revolve", "profile": items, "angle": 360.0})


def teardrop(*, length: float = 50.0, max_diameter: float = 22.0,
             nose_fraction: float = 0.35):
    """Revolved teardrop: rounded nose at the base blending to a pointed tail."""
    if length <= 0 or max_diameter <= 0:
        raise OpError("teardrop needs length > 0 and max_diameter > 0")
    if not (0.1 <= nose_fraction <= 0.6):
        raise OpError("nose_fraction must be 0.1-0.6")
    r_max = max_diameter / 2.0
    nose_len = nose_fraction * length
    items = [["L", 0.0, 0.0]]
    samples = 14
    for k in range(1, samples + 1):
        t = (math.pi / 2) * (k / samples)
        items.append(["L", r_max * math.sin(t), nose_len * (1.0 - math.cos(t))])
    items.append(["L", 0.0, length])
    return make_sketch_solid({"op": "revolve", "profile": items, "angle": 360.0})


def ogive(*, length: float = 40.0, base_diameter: float = 20.0):
    """Tangent-ogive nose cone (standard aero formula) — one exact circular arc
    from the base circle to the tip, revolved. Base at z=0, tip at z=length."""
    if length <= 0 or base_diameter <= 0:
        raise OpError("ogive needs length > 0 and base_diameter > 0")
    r = base_diameter / 2.0
    if length <= r:
        raise OpError("ogive needs length > base radius (else use a dome)")
    rho = (r * r + length * length) / (2.0 * r)            # ogive circle radius
    r_mid = math.sqrt(rho * rho - (length / 2.0) ** 2) + r - rho  # meridian at z=L/2
    items = [["L", 0.0, 0.0], ["L", r, 0.0],
             ["A", r_mid, length / 2.0, 0.0, length]]
    return make_sketch_solid({"op": "revolve", "profile": items, "angle": 360.0})


def airfoil(*, chord: float = 60.0, span: float = 100.0, thickness_pct: float = 12.0,
            camber_pct: float = 0.0, camber_pos_pct: float = 40.0):
    """NACA 4-digit wing section extruded along the span (closed trailing edge).
    thickness_pct 12 = NACA xx12; camber_pct/camber_pos_pct give the first two
    digits (e.g. 2 and 40 -> NACA 2412)."""
    if chord <= 0 or span <= 0:
        raise OpError("airfoil needs chord > 0 and span > 0")
    if not (1.0 <= thickness_pct <= 40.0):
        raise OpError("thickness_pct must be 1-40")
    if camber_pct < 0 or not (10.0 <= camber_pos_pct <= 90.0):
        raise OpError("camber_pct must be >= 0 and camber_pos_pct 10-90")
    t = thickness_pct / 100.0
    m = camber_pct / 100.0
    p = camber_pos_pct / 100.0

    def yt(xc):  # half-thickness, closed-TE coefficient set
        return 5.0 * t * (0.2969 * math.sqrt(xc) - 0.1260 * xc - 0.3516 * xc ** 2
                          + 0.2843 * xc ** 3 - 0.1036 * xc ** 4)

    def camber(xc):
        if m <= 0:
            return 0.0, 0.0
        if xc < p:
            return (m / p ** 2) * (2 * p * xc - xc ** 2), (2 * m / p ** 2) * (p - xc)
        return (m / (1 - p) ** 2) * ((1 - 2 * p) + 2 * p * xc - xc ** 2), \
               (2 * m / (1 - p) ** 2) * (p - xc)

    n = 24  # cosine-spaced stations per surface
    stations = [0.5 * (1 - math.cos(math.pi * k / n)) for k in range(n + 1)]
    upper, lower = [], []
    for xc in stations:
        yc, dyc = camber(xc)
        th = math.atan(dyc)
        half = yt(xc)
        upper.append((xc - half * math.sin(th), yc + half * math.cos(th)))
        lower.append((xc + half * math.sin(th), yc - half * math.cos(th)))
    # closed loop: TE -> upper -> LE -> lower -> TE (auto-close seals the last leg)
    loop = list(reversed(upper)) + lower[1:]
    items = [["L", x * chord, y * chord] for (x, y) in loop]
    return make_sketch_solid({"op": "extrude", "profile": items,
                              "amount": span, "plane": "XY"})


# ---------------------------------------------------------------------------
# A marine light bezel as a parametric TEMPLATE: every piece
# changeable — outer taper, height, wall, bore, top bevel, and the inner nubs
# (style cone/oval/tab, size, protrusion, height position). Defaults: (Ø84 -> Ø82 taper, H12, bore Ø50.8, conical
# nubs near the rim). The part itself sits open-side-down over the light.
# ---------------------------------------------------------------------------

def light_bezel(*, outer_base_d: float = 84.0, outer_top_d: float = 82.0,
                height: float = 12.0, wall: float = 2.0, bore_d: float = 50.8,
                bevel: float = 1.5, nub_style: str = "cone", nub_count: int = 3,
                nub_d: float = 5.0, nub_protrusion: float = 2.5,
                nub_len: float = 6.0, nub_z: float = 3.0,
                nub_start_deg: float = 0.0):
    """Marine light bezel ring: open-bottom tapered cup, flat top ring with an
    outer-corner bevel, a through-bore, and snap/locating nubs on the inner wall.
    nub_style: cone (conical bump) | oval (tangential rounded bar, flattened
    top-to-bottom) | tab (rectangular). nub_d is the top-to-bottom size for all
    styles; nub_len is the tangential length for oval/tab."""
    r_ob, r_ot, r_bore = outer_base_d / 2.0, outer_top_d / 2.0, bore_d / 2.0
    if not (0 < r_ot <= r_ob):
        raise OpError("need 0 < outer_top_d <= outer_base_d")
    if height <= 0 or wall <= 0 or height <= wall:
        raise OpError("need height > wall > 0")
    if not (0 < r_bore < r_ot - wall):
        raise OpError("bore must be > 0 and clear the inner wall (bore_d < outer_top_d - 2*wall)")
    if bevel < 0 or bevel >= min(height, r_ot - r_bore):
        raise OpError("bevel must be >= 0 and smaller than the top ring")

    z_under = height - wall
    r_in_base, r_in_lip = r_ob - wall, r_ot - wall

    def outer_radius_at(z):
        return r_ob + (r_ot - r_ob) * (z / height)

    def inner_radius_at(z):
        return r_in_base + (r_in_lip - r_in_base) * (z / z_under)

    if bevel > 0:
        top_run = [["L", outer_radius_at(height - bevel), height - bevel],
                   ["L", r_ot - bevel, height], ["L", r_bore, height]]
    else:
        top_run = [["L", r_ot, height], ["L", r_bore, height]]
    items = [["L", r_ob, 0.0], *top_run,
             ["L", r_bore, z_under], ["L", r_in_lip, z_under], ["L", r_in_base, 0.0]]
    body_shape = make_sketch_solid({"op": "revolve", "profile": items, "angle": 360.0})
    part = b.Solid(body_shape)  # lift the revolved TopoDS solid into build123d algebra

    # inner-wall nubs
    style = (nub_style or "cone").lower()
    if style not in ("cone", "oval", "tab"):
        raise OpError("nub_style must be cone, oval, or tab")
    if nub_count > 0:
        embed = 1.0
        half_ax = (nub_d / 2.0) if style != "tab" else (nub_d / 2.0)
        z_lo, z_hi = half_ax, z_under - half_ax
        if not (z_lo <= nub_z <= z_hi):
            raise OpError(f"nub_z must be {z_lo:.1f}-{z_hi:.1f} for this nub size (very top = {z_hi:.1f})")
        if nub_protrusion <= 0 or nub_protrusion >= r_bore:
            raise OpError("nub_protrusion must be > 0 and smaller than the bore radius")
        result = part
        for i in range(int(nub_count)):
            theta = nub_start_deg + i * (360.0 / nub_count)
            r_wall = inner_radius_at(nub_z)
            if style == "cone":
                cone_h = nub_protrusion + embed
                nub = b.Cone(bottom_radius=nub_d / 2.0, top_radius=0.0, height=cone_h,
                             align=(b.Align.CENTER, b.Align.CENTER, b.Align.MIN))
                nub = nub.rotate(b.Axis.Y, -90)          # apex -> -X (radially inward)
                nub = nub.rotate(b.Axis.Z, theta)
                r_seat = r_wall + embed
                px = r_seat * math.cos(math.radians(theta))
                py = r_seat * math.sin(math.radians(theta))
                nub = b.Pos(px, py, nub_z) * nub
            elif style == "oval":
                # tangential rounded bar: cylinder axis along the wall tangent,
                # circular in the (radial, axial) plane -> flattened look inside
                rad = nub_d / 2.0
                nub = b.Cylinder(radius=rad, height=nub_len)
                nub = nub.rotate(b.Axis.X, 90)           # axis Z -> Y (tangential at theta=0)
                nub = nub.rotate(b.Axis.Z, theta)
                r_center = r_wall - nub_protrusion + rad  # innermost point = r_wall - protrusion
                px = r_center * math.cos(math.radians(theta))
                py = r_center * math.sin(math.radians(theta))
                nub = b.Pos(px, py, nub_z) * nub
            else:  # tab
                depth = nub_protrusion + embed
                nub = b.Box(depth, nub_len, nub_d)       # radial, tangential, axial
                nub = nub.rotate(b.Axis.Z, theta)
                r_center = r_wall - nub_protrusion + depth / 2.0  # inner face protrudes by nub_protrusion
                px = r_center * math.cos(math.radians(theta))
                py = r_center * math.sin(math.radians(theta))
                nub = b.Pos(px, py, nub_z) * nub
            result = result + nub
        part = result

    shape = part.wrapped if hasattr(part, "wrapped") else part
    if shape is None or shape.IsNull():
        raise OpError("light_bezel produced a null shape")
    return shape
