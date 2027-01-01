"""OUTLINE · flat outlines with round corners, and plates made from them with their edge breaks built in.

Running `fillet` over the edges of a fused SOLID is one of the surest ways to a part that measures
right and exports broken. So nothing here touches a solid's edges: an outline is one closed wire
drawn round from the start, and a plate is that outline extruded once with its edge break lofted in.

A break on a TOP edge is free: the new face points up. A break on a BOTTOM edge is an overhang and
costs bed contact, so it is off unless it is asked for.
"""

import math

from build123d import CenterArc, Circle, Kind, Line, Mode, Plane, Pos, Rot, Sketch, Spline, extrude, loft, make_face, offset

__all__ = ["OutlineError", "R_CORNER", "R_ROOT", "EDGE", "GRIP", "disc", "rosette", "ring_arc", "plate"]


class OutlineError(RuntimeError):
    pass


R_CORNER = 1.2  # convex corner on a strut, arm or lug, in plan     (band 1.0 .. 1.5)
R_ROOT = 2.0  # concave corner where a strut meets a hub or rim   (band 1.5 .. 2.5)
EDGE = 0.6  # break on a free top edge                          (band 0.5 .. 0.8)
GRIP = 0.8  # break on anything a hand actually grips           (floor 0.6)

_BREAK_STEPS = 4  # sections through a quarter round. 1 would be a chamfer.


def disc(r, at=(0.0, 0.0)):
    """A plain circle, for a hub or a boss."""
    if r <= 0:
        raise OutlineError(f"a disc needs a positive radius, got {r}")
    return Pos(at[0], at[1]) * Circle(r, mode=Mode.PRIVATE)


def rosette(n, r_mean, amp, *, at=(0.0, 0.0), deg=0.0, samples=24):
    """A fluted round section with NO edges in it anywhere: r(a) = r_mean + amp * cos(n * a).

    This is what a grip should be. Twelve scallops DRILLED into a cylinder leave twelve ridges
    between them, and every ridge has two edges where the cutter broke the surface: on
    one pad that measured 72 square edges at 60 to 80 degrees, on the part a hand holds.

    A cosine has no edges to break. The ridges are as round as the valleys, the section is
    tangent continuous the whole way round, and the flute depth stays what it was: peak to
    valley is 2 * amp, so a 0.9 mm flute is amp 0.45.

    Sampled per lobe rather than globally, so the point count scales with the number of flutes
    and a 24 lobe grip is drawn as carefully as a 6 lobe one. `sharp_corners` on the result
    reads zero, which is the check that this is a curve and not a polygon wearing one's coat.
    """
    if n < 2:
        raise OutlineError("a rosette needs at least two lobes")
    if amp <= 0 or amp >= r_mean / 2.0:
        raise OutlineError(
            f"an amplitude of {amp} on a mean radius of {r_mean} is not a flute"
        )

    total = n * samples
    pts = []
    for i in range(total):
        a = 2.0 * math.pi * i / total
        r = r_mean + amp * math.cos(n * a)
        pts.append((r * math.cos(a), r * math.sin(a), 0.0))
    pts.append(pts[0])
    face = make_face(Spline(*pts, mode=Mode.PRIVATE), mode=Mode.PRIVATE)
    return Pos(at[0], at[1]) * (Rot(Z=deg) * face)


def ring_arc(r_in, r_out, deg0, deg1):
    """A sector of an annulus, as one closed wire of real arcs. For a strap or a partial rim."""
    if r_out <= r_in:
        raise OutlineError(f"ring_arc needs r_out {r_out} > r_in {r_in}")
    span = deg1 - deg0
    if abs(span) < 1e-9 or abs(span) >= 360.0:
        raise OutlineError(
            f"a ring_arc spans more than nothing and less than a full turn, got {span}"
        )

    def pt(r, deg):
        a = math.radians(deg)
        return (r * math.cos(a), r * math.sin(a), 0.0)

    edges = [
        CenterArc((0, 0, 0), r_out, deg0, span, mode=Mode.PRIVATE),
        Line(pt(r_out, deg1), pt(r_in, deg1), mode=Mode.PRIVATE),
        CenterArc((0, 0, 0), r_in, deg1, -span, mode=Mode.PRIVATE),
        Line(pt(r_in, deg0), pt(r_out, deg0), mode=Mode.PRIVATE),
    ]
    return make_face(edges, mode=Mode.PRIVATE)


def _offset(sketch, amount, what):
    """`offset`, with its two different ways of saying no turned into one.

    Asked to erode a sketch by more than it has to give, build123d answers in two ways
    depending on which wire runs out first: it hands back nothing, or OCC raises
    `Unexpected result type` from deep inside `offset_2d`. Both mean the same thing to a
    caller and neither of them means what the traceback says, so they are caught here and
    reported as the dimension problem they actually are.
    """
    try:
        out = offset(sketch, amount, kind=Kind.ARC, mode=Mode.PRIVATE)
    except Exception as ex:
        raise OutlineError(
            f"{what}: offsetting by {amount:+.3f} mm failed ({ex})"
        ) from ex
    if out is None or not out.faces():
        raise OutlineError(f"{what}: offsetting by {amount:+.3f} mm left nothing at all")
    return out


def plate(
    sketch,
    z0,
    h,
    *,
    top=EDGE,
    bottom=0.0,
    steps=_BREAK_STEPS,
    style="round",
    windows=True,
):
    """Extrude a softened outline from z0 to z0 + h, with the edge breaks LOFTED IN.

    `top` and `bottom` are break heights, not chamfer widths, and they default the way they do
    for a printing reason rather than a taste one: the part that meets the build plate keeps its
    square edge because that edge is doing a job and is already the best formed edge on the
    solid, and the free edge above it gets the break. A part that prints upside down passes
    `bottom=` instead, and a part suspended in the middle of an assembly passes both.

    The break is a quarter round rather than a chamfer, because a round reads under a fingertip where a 0.6 mm chamfer does not. `steps=1` gives
    a chamfer if one is ever wanted.
    """
    if h <= 0:
        raise OutlineError(f"a plate needs a positive height, got {h}")
    if top + bottom >= h:
        raise OutlineError(
            f"breaks of {top} and {bottom} do not fit in a plate {h} thick; "
            f"they would meet in the middle and the part would have no side wall left"
        )

    core_z0 = z0 + bottom
    core_h = h - top - bottom
    body = extrude(Plane.XY.offset(core_z0) * sketch, amount=core_h)

    # WHICH WAY THE CORE WENT IS CHECKED, because `extrude` follows the sketch's own normal and
    # a sketch that came back off a section faces DOWN. Built from one of those, the core ran
    # from z0 downward while the top break was placed where the core's top should have been, so
    # the part came back as two disconnected slabs with the whole height of air between them.
    # Its bounding box was the right size and its volume was plausible, and every finish
    # measurement taken off it was nonsense. Two lines, and it cannot happen again.
    bb = body.bounding_box()
    if abs(bb.min.Z - core_z0) > 1e-6 or abs(bb.max.Z - (core_z0 + core_h)) > 1e-6:
        raise OutlineError(
            f"the core extruded to z {bb.min.Z:.3f}..{bb.max.Z:.3f} where "
            f"{core_z0:.3f}..{core_z0 + core_h:.3f} was asked for; this outline's normal "
            f"points the wrong way"
        )

    if style not in ("round", "chamfer"):
        raise OutlineError(f"a break is 'round' or 'chamfer', not {style!r}")
    n_steps = 1 if style == "chamfer" else steps

    # THE OUTER BOUNDARY AND THE WINDOWS ARE HANDLED SEPARATELY, and NEITHER of them is found
    # by asking the face for its inner wires.
    #
    # That enumeration is not reliable here. OCC's 2D fillet hands back a face whose holes are
    # still in the geometry and no longer reachable through `inner_wires()`, and build123d's
    # `offset` walks exactly that list inside a bare `except: pass`. So an offset of a filleted
    # plate silently FILLS ITS WINDOWS IN: one plan measured 2046 mm2 and
    # its inward offset 4318, a solid disc, and every edge break built from it was a
    # break on a part that does not exist.
    #
    # The windows are DERIVED instead, by subtracting the plan from its own outer boundary.
    # That is a boolean, and a boolean knows about the holes whatever the wire list says. Each
    # window then gets its own break as a separate cutter, which is a better part anyway: the
    # edge you look at through a window is broken now, and it never was before.
    for face in sketch.faces():
        outer = make_face(face.outer_wire(), mode=Mode.PRIVATE)
        try:
            if top > 0:
                body = body + _loft_break(
                    outer, core_z0 + core_h, top, n_steps, True, -1.0, "perimeter"
                )
            if bottom > 0:
                body = body + _loft_break(
                    outer, core_z0, bottom, n_steps, False, -1.0, "perimeter"
                )
        except Exception as ex:
            raise OutlineError(
                f"the edge break could not be built on this outline's perimeter ({ex})"
            ) from ex

        wins = (outer - Sketch([face])) if windows else None
        for i, w in enumerate(wins.faces() if wins is not None else []):
            if w.area < 1e-6:
                continue
            # The window's cutter OPENS OUT as it rises, so the material recedes and the edge
            # you look at through the opening is broken exactly like the outside is. Same
            # radius, opposite sign, so the two read as one continuous break round the part.
            # ONE SECTION, always: a window's break is a straight chamfer even when the
            # perimeter's is a round. That is not a style choice, it is the only one that
            # builds. A quarter round through four sections OPENING OUT produces a loft solid
            # with a hole in it near the base: sectioned at 0.02 above its own bottom face it
            # has no material at all, and subtracting that from the plate leaves a lip
            # overhanging into every window. Measured on one plate at 98.79 mm2 of
            # island across four windows, against 0.00 for the same part with the windows cut
            # straight. A chamfer over one section goes 572.13 mm2 to 641.86 and is sound.
            try:
                if top > 0:
                    body = body - _loft_break(
                        w, core_z0 + core_h, top, 1, True, +1.0, f"window {i}"
                    )
                if bottom > 0:
                    body = body - _loft_break(
                        w, core_z0, bottom, 1, False, +1.0, f"window {i}"
                    )
            except Exception as ex:
                raise OutlineError(
                    f"window {i}'s edge break could not be built ({ex})"
                ) from ex
    if len(body.solids()) != len(sketch.faces()):
        raise OutlineError(
            f"the plate came back as {len(body.solids())} solids from {len(sketch.faces())} "
            f"face(s); the core and its edge breaks did not meet"
        )

    # AND THE BREAK HAS TO BE THERE. Every one of these operations follows the sketch's own
    # normal, so a break can be built perfectly and land INSIDE the core, adding nothing. The
    # part is then a plate with a square edge that reports success. Measure the height.
    bb = body.bounding_box()
    if abs(bb.min.Z - z0) > 1e-6 or abs(bb.max.Z - (z0 + h)) > 1e-6:
        raise OutlineError(
            f"the finished plate spans z {bb.min.Z:.3f}..{bb.max.Z:.3f} where "
            f"{z0:.3f}..{z0 + h:.3f} was asked for; an edge break went the wrong way and "
            f"was absorbed into the core"
        )
    return body


def _loft_break(face, z_face, b, steps, up, sign, what):
    """One quarter round, lofted through a hole-free face offset by `sign` as it rises."""
    secs = [Plane.XY.offset(z_face) * face]
    for k in range(1, steps + 1):
        th = math.pi / 2.0 * k / steps
        dz = b * math.sin(th)
        inset = b * (1.0 - math.cos(th))
        moved = _offset(
            face,
            sign * inset,
            f"an edge break of {b:.2f} does not fit this {what}. Use a smaller break "
            f"or a wider strut",
        )
        if len(moved.faces()) != 1:
            raise OutlineError(
                f"an edge break of {b:.2f} split this {what} into {len(moved.faces())} "
                f"pieces on the way {'in' if sign < 0 else 'out'}; the part is too narrow "
                f"somewhere for that break"
            )
        secs.append(Plane.XY.offset(z_face + (dz if up else -dz)) * moved)
    solid = loft(secs)
    if len(solid.solids()) != 1:
        raise OutlineError(
            f"the {what}'s edge break lofted into {len(solid.solids())} solids"
        )
    return solid
