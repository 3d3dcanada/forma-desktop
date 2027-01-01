"""ISO metric threads as one solid.

A thread is a screw-shaped body: every slice across its axis is the same shape, only turned. So the
slice is drawn once and twisted along the axis, one full turn for each pitch. That gives one solid
with six faces, exact in volume, and the head or the nut around it is an ordinary fuse or cut.

The usual ways fail in the kernel: `bd_warehouse` returns the ridge as one loose piece for each turn
beside the core (an M8 x 30 screw is 26 solids, its STL has gaps, and fusing them takes 5 s and
still leaves the gaps); cutting a V along a helix can leave the rod as it was, without an error.

    from domains.mechanisms.threads import thread, threaded
    rod = thread(8, 1.25, 30)                                       # M8, from z = 0 to z = 30
    part -= Pos(20, 0, 0) * thread(8, 1.25, 12, clearance=0.2)      # a tapped hole that prints
    bolt = threaded(HexHeadScrew("M8-1.25", 30))                    # any screw or nut of bd_warehouse

Profile: ISO 68-1, 60 degrees, a flat of P/8 on the crest and P/4 at the root.
"""
from __future__ import annotations

import math

from build123d import (Align, Axis, Box, Curve, Cylinder, Edge, Face, GeomType, Part, Polyline, Pos, Rot, Shell, Solid, Spline, ThreePointArc, chamfer, make_face)

__all__ = ["thread", "threaded", "thread_area", "ridge"]

_UP = (Align.CENTER, Align.CENTER, Align.MIN)
_DEPTH = 0.625 * math.sqrt(3) / 2       # of the ridge, in pitches
_ROOT, _FLANK, _CREST = 90, 112.5, 45   # degrees of the slice: P/4, 5/16 P and P/8 of the axis


def _radii(diameter: float, pitch: float, clearance: float) -> tuple[float, float]:
    root = diameter / 2 - _DEPTH * pitch
    if pitch <= 0 or root <= 0:
        raise ValueError(f"a thread of {diameter:g} mm cannot have a pitch of {pitch:g} mm")
    return root + clearance, diameter / 2 + clearance


def thread_area(diameter: float, pitch: float, clearance: float = 0.0) -> float:
    """The area of the slice, which times the length is the volume of a rod without a chamfer."""
    low, high = _radii(diameter, pitch, clearance)
    return math.pi / 360 * (_ROOT * low * low + _CREST * high * high + 2 * _FLANK * (low * low + low * high + high * high) / 3)


def _slice(low: float, high: float):
    def at(radius, degrees):
        return radius * math.cos(math.radians(degrees)), radius * math.sin(math.radians(degrees))

    def flank(start, end, turn):        # the radius grows evenly with the angle
        return Spline(*[at(start + (end - start) * i / 12, turn + _FLANK * i / 12) for i in range(13)])

    up, over, down = _ROOT / 2, _ROOT / 2 + _FLANK, _ROOT / 2 + _FLANK + _CREST
    return make_face(Curve() + [ThreePointArc(at(low, -up), at(low, 0), at(low, up)), flank(low, high, up),
                                ThreePointArc(at(high, over), at(high, over + _CREST / 2), at(high, down)), flank(high, low, down)]).face()


def thread(diameter: float, pitch: float, length: float, *, clearance: float = 0.0, chamfered: bool = False) -> Part:
    """A right-hand ISO thread from z = 0 up to z = length.

    `clearance` moves the whole surface outwards: about 0.1 for a nut that turns freely, 0.2 for a
    tapped hole in a print. `chamfered` breaks the far end down to the root, as on a screw's tip.
    """
    low, high = _radii(diameter, pitch, clearance)
    if length <= 0:
        raise ValueError(f"length must be more than 0, not {length:g}")
    part = Part() + Solid.extrude_linear_with_rotation(_slice(low, high), (0, 0, 0), (0, 0, length), 360 * length / pitch)
    if chamfered:
        spare = 0.5
        around = Cylinder(high + spare, length, align=_UP)
        part &= chamfer(around.edges().filter_by(GeomType.CIRCLE).sort_by(Axis.Z)[-1], min(high - low + spare, length * 0.9))
    return part


def ridge(near: float, near_width: float, far: float, far_width: float, pitch: float, turns: float) -> Solid:
    """One turn after another of a ridge, as jars and bottle caps have it: right-hand, from the radius `near` to the
    radius `far`, as wide there along the axis as is given, with its middle at z = 0 on the X axis and blunt at both
    ends. Let `near` lie 0.3 mm in the wall it stands on, and fuse the two. A ridge that gets narrower by as much
    as it stands out, on each side, has flanks of 45 degrees and prints without support."""
    if min(near, near_width, far, far_width, pitch, turns) <= 0 or max(near_width, far_width) >= pitch:
        raise ValueError("a ridge needs sizes above 0 and must be narrower than its pitch")
    low, high, over, back = (Pos(0, 0, up) * Edge.make_helix(pitch, pitch * turns, radius) for radius, up in
                             ((near, -near_width / 2), (far, -far_width / 2), (far, far_width / 2), (near, near_width / 2)))
    sides = [Face.make_surface_from_curves(one, other) for one, other in ((low, high), (high, over), (over, back), (back, low))]
    ends = [make_face(Polyline(*[line @ end for line in (low, high, over, back)], close=True)).face() for end in (0, 1)]
    solid = Solid(Shell(sides + ends))
    return solid if solid.volume > 0 else Solid(solid.wrapped.Reversed())


def threaded(fastener, *, clearance: float = 0.1) -> Part:
    """A `bd_warehouse` screw or nut with its real thread. `clearance` is for nuts only."""
    diameter, pitch = fastener.thread_diameter, fastener.thread_pitch
    plain = Part() + fastener.solids().sort_by(lambda s: s.volume)[-1]
    box = plain.bounding_box()
    if hasattr(fastener, "nut_diameter"):
        # The library bores its nuts to the full diameter, so the ridge has to be filled in before it is cut.
        bore = [f for f in plain.faces().filter_by(GeomType.CYLINDER) if f.radius and abs(f.radius - diameter / 2) < 0.1 * diameter]
        if not bore:
            raise ValueError(f"{type(fastener).__name__} has no plain bore to thread; make it with simple=True")
        low, high = min(f.bounding_box().min.Z for f in bore), max(f.bounding_box().max.Z for f in bore)
        spare = diameter / 2 + clearance + 0.1 * pitch
        full = plain + Pos(0, 0, low) * Cylinder(spare, high - low, align=_UP)
        return full - Pos(0, 0, low) * thread(diameter, pitch, high - low, clearance=clearance)
    # The library leaves the part of the shank that has the thread at the thread's root.
    shank = [f for f in plain.faces().filter_by(GeomType.CYLINDER) if abs(f.bounding_box().min.Z - box.min.Z) < 1e-3]
    if len(shank) != 1:
        raise ValueError(f"{type(fastener).__name__} has no plain shank to thread; make it with simple=True")
    top = shank[0].bounding_box().max.Z
    side = 4 * max(box.size.X, box.size.Y)
    head = plain & Pos(0, 0, top) * Box(side, side, box.size.Z, align=_UP)
    # From the head down, so that the chamfered end is the tip.
    return head + Pos(0, 0, top) * Rot(180, 0, 0) * thread(diameter, pitch, top - box.min.Z, chamfered=True)
