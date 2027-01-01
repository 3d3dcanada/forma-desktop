"""Linked joints between two pieces (WO-25).

A joint is a single editable relationship, not a baked feature: it stores the two
piece ids + one set of params (type, diameter, count, spacing, clearance, …) and
`scene.evaluate()` applies its mating geometry to BOTH pieces every rebuild. So
editing the joint once (change the diameter, switch pin→magnet, add a pin) updates
the mating features on both pieces at the same time: one button, both pieces
stay in sync.

Types:
  - pin    : piece A grows N round pins that cross the seam; piece B gets N sockets
             (grown by `clearance` on the SOCKET SIDE ONLY, so the printed pin
             press-fits and the tenon is never shrunk to a sloppy double-clearance).
  - dowel  : both pieces get N through-holes (a separate dowel rod, not modelled,
             joins them); both holes carry clearance since both mate to the rod.
  - magnet : both pieces get N blind cylindrical pockets on their mating faces,
             sized for the magnet + clearance.

Placement is automatic: the joint axis is the direction the two piece centroids are
most separated (the seam normal), the seam sits at their midpoint, and the pins are
spread evenly along the longer in-plane direction. Everything is overridable via
params (`axis`, `seam`, `spacing`) for fine control.
"""
from __future__ import annotations

import build123d as bd

from . import catalogue, occt, ops
from .errors import InputError

JOINT_TYPES = ("pin", "dowel", "magnet")
_AXES = ("x", "y", "z")


def check_params(params: dict) -> None:
    """Refuse a joint setting that would otherwise be ignored."""
    catalogue.check_keys(params, (*default_params(), "axis", "seam"), "joint")
    for key in ("diameter", "count", "depth", "spacing", "clearance"):
        if key in params and (not catalogue.is_number(params[key]) or params[key] < 0
                              or (params[key] == 0 and key in ("diameter", "count", "depth"))):
            raise InputError(f"joint {key} must be a number above 0, not {params[key]!r}")
    if params.get("type", "pin") not in JOINT_TYPES:
        raise InputError(f"unknown joint type {params['type']!r}: use {', '.join(JOINT_TYPES)}")
    if params.get("axis") not in (None, *_AXES):
        raise InputError(f"joint axis must be x, y or z, not {params['axis']!r}")
    if params.get("seam") is not None:
        catalogue.vector(params["seam"], "joint seam")


def default_params() -> dict:
    return {"type": "pin", "diameter": 4.0, "count": 2, "depth": 6.0,
            "spacing": 12.0, "clearance": 0.2}


# --- geometry helpers -------------------------------------------------------
def _centroid(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    c = props.CentreOfMass()
    return (c.X(), c.Y(), c.Z())


def _cylinder(center, axis: str, radius: float, length: float):
    """A cylinder of `length` and `radius`, centred at `center`, running along the
    world `axis` ('x'|'y'|'z'). Returns a TopoDS_Shape."""
    cyl = bd.Cylinder(radius, length)  # along +Z, centred at origin
    if axis == "x":
        cyl = bd.Rotation(0, 90, 0) * cyl
    elif axis == "y":
        cyl = bd.Rotation(90, 0, 0) * cyl
    placed = bd.Pos(center[0], center[1], center[2]) * cyl
    part = placed.part if hasattr(placed, "part") else placed
    return part.wrapped


def _axis_index(axis: str) -> int:
    return _AXES.index(axis)


def resolve_placement(solid_a, solid_b, params: dict) -> dict:
    """Work out the joint axis, seam point, spread direction and per-piece pin
    locations from the two solids (falling back to any explicit params). Returned
    dict is what `apply()` consumes; the service also hands it back so the UI can
    show where the joint landed."""
    ca = _centroid(solid_a)
    cb = _centroid(solid_b)
    delta = [cb[i] - ca[i] for i in range(3)]

    axis = params.get("axis")
    if axis not in _AXES:
        axis = _AXES[max(range(3), key=lambda i: abs(delta[i]))]
    ai = _axis_index(axis)

    seam = params.get("seam")
    if not seam or len(seam) != 3:
        seam = [(ca[i] + cb[i]) / 2.0 for i in range(3)]

    # spread along the wider in-plane axis of the two bodies so pins line up along
    # the long edge of the seam
    perp = [i for i in range(3) if i != ai]
    ba, bb = occt.loose(solid_a), occt.loose(solid_b)
    extent = {i: max(ba[i + 3] - ba[i], bb[i + 3] - bb[i]) for i in perp}
    spread_i = max(perp, key=lambda i: extent[i])

    count = max(1, int(params.get("count", 2)))
    spacing = float(params.get("spacing", 12.0))
    locs = []
    for k in range(count):
        off = (k - (count - 1) / 2.0) * spacing
        loc = list(seam)
        loc[spread_i] += off
        locs.append(loc)

    sign_a = 1.0 if (ca[ai] - seam[ai]) >= 0 else -1.0
    return {"axis": axis, "axis_index": ai, "seam": seam, "spread_index": spread_i,
            "locations": locs, "sign_a": sign_a, "sign_b": -sign_a}


def apply(solid_a, solid_b, params: dict):
    """Return (new_a, new_b) with the joint's mating geometry cut/fused into each.
    Never raises for a plain miss — an op that fails on one piece leaves that piece
    unchanged so a bad joint can't wipe a body (the caller still has both solids)."""
    place = resolve_placement(solid_a, solid_b, params)
    jtype = params.get("type", "pin")
    if jtype not in JOINT_TYPES:
        raise ops.OpError(f"unknown joint type {jtype!r}")
    axis = place["axis"]
    ai = place["axis_index"]
    d = float(params.get("diameter", 4.0))
    depth = float(params.get("depth", 6.0))
    clr = float(params.get("clearance", 0.2))
    r = d / 2.0
    a, b = solid_a, solid_b

    for loc in place["locations"]:
        if jtype == "pin":
            pin = _cylinder(loc, axis, r, depth * 2.0)                 # crosses the seam
            sock = _cylinder(loc, axis, r + clr, depth * 2.0 + 1.0)    # socket + clearance
            a = _safe(ops.boolean, a, pin, "fuse")
            b = _safe(ops.boolean, b, sock, "cut")
        elif jtype == "dowel":
            through = depth * 4.0 + 2.0
            hole = _cylinder(loc, axis, r + clr, through)
            a = _safe(ops.boolean, a, _cylinder(loc, axis, r + clr, through), "cut")
            b = _safe(ops.boolean, b, hole, "cut")
        elif jtype == "magnet":
            # blind pocket from the seam into each piece along its inward direction
            ca_center = list(loc); ca_center[ai] += place["sign_a"] * depth / 2.0
            cb_center = list(loc); cb_center[ai] += place["sign_b"] * depth / 2.0
            a = _safe(ops.boolean, a, _cylinder(ca_center, axis, r + clr, depth), "cut")
            b = _safe(ops.boolean, b, _cylinder(cb_center, axis, r + clr, depth), "cut")
    return a, b


def _safe(fn, shape, tool, mode):
    try:
        return fn(shape, tool, mode)
    except Exception:  # noqa: BLE001 — a single failed pin must not destroy the body
        return shape
