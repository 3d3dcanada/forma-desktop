"""FITTINGS · small parts that many designs need, and that are easy to get slightly wrong.

1. A PINCH PAD IS CLOSED ON ITS TOUCH FACE, so it covers the post and is pleasant to hold.

2. LONG THIN POSTS AND PINS PRINT LYING DOWN. A sliver cut off one side makes a flat that lies on
   the bed, and the part still works.

3. PRINTED PINS, NOT OFFCUTS OF FILAMENT.

THE TRADE ON A FLAT, WHICH IS REAL AND IS THEREFORE MEASURED HERE RATHER THAN ASSUMED
-------------------------------------------------------------------------------------
Standing, a printed cylinder is round because every layer is a circle. Lying down it is stronger
in bending, because the layers run along the axis instead of across it, and it cannot be swept
off the bed by a nozzle catch. What it loses is roundness, and a post is
either a journal something turns on or a guide something slides on.

The cost is exact and it is not the flat's depth as a fraction of the diameter, which is the
number that looks alarming. Across the flat a shaft can move by `flat_depth` further than it
could when round, so:

    worst radial slop = (bore_radius - shaft_radius) + flat_depth

`flatted_rod` returns that number whenever it is told the bore, and the caller has to look at
it. A flat that is a fraction of the existing clearance costs a little play. A flat that is a
multiple of it means the part rocks in its bore, and a rocking journal is felt
immediately.

WHY THE TOUCH FACE GOES ON THE BED
A capped pad prints touch face DOWN. That puts the one surface a fingertip ever meets flat on
the build plate, which is the best finish an FDM printer can produce, and it opens the socket
upward so the part needs no support at all. Printed the other way up the socket's roof is a flat
downward disc: on an 18 mm pad that is 117 mm2 of island, and the self-check below prints both
numbers rather than asserting the choice.

    ./.venv/bin/python -u -m domains.mechanisms.fittings
"""

import math

from build123d import Axis, Box, Cone, Cylinder, Plane, Pos, Rot, chamfer, extrude, loft

__all__ = ["FitError", "capped_pad", "flatted_rod", "retaining_pin", "d_bore",
           "snap_spigot", "snap_socket", "snap_strain", "SNAP_STRAIN_LIMIT",
           "flat_at", "face_key",
           "measure_cap", "measure_flat", "bed_contact", "lies_flat"]


class FitError(RuntimeError):
    pass


# ===========================================================================================
# Measurement · every fact these return is read off the finished solid
# ===========================================================================================

def _classifier(solid):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    cl = BRepClass3d_SolidClassifier(solid.wrapped)

    def inside(x, y, z):
        cl.Perform(gp_Pnt(x, y, z), 1e-7)
        return cl.State() == TopAbs_IN
    return inside


def measure_cap(pad, *, x=0.0, y=0.0, max_h=50.0, tol=1e-4):
    """How much material is actually left over the socket, walked up the pad's own axis.

    A socket stated as a depth can still break through, and an assert on
    the ARGUMENTS will happily agree that it did not. So walk the axis of the finished solid
    from the touch face upward and find where the material stops. If the socket broke through,
    this returns 0.
    """
    inside = _classifier(pad)
    z0 = pad.bounding_box().min.Z
    if not inside(x, y, z0 + tol):
        return 0.0
    lo, hi = z0 + tol, z0 + max_h
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if inside(x, y, mid):
            lo = mid
        else:
            hi = mid
    return hi - z0


def measure_flat(rod, *, axis="Z"):
    """The flat's chord width and the round arc left, measured off the solid's faces.

    Reads the one planar face whose normal is the flat's normal and takes its width. A flat that
    missed the rod entirely leaves no such face, and this returns 0.0, which is the answer.
    """
    best = 0.0
    for f in rod.faces():
        if "PLANE" not in str(f.geom_type).upper():
            continue
        n = f.normal_at(f.center())
        if abs(n.X) < 0.99:            # the flat is authored on +X
            continue
        bb = f.bounding_box()
        best = max(best, bb.size.Y if axis == "Z" else bb.size.Y)
    return best


def flat_at(solid, *, at=(0.0, 0.0), z=0.0, max_r=60.0, tol=1e-4):
    """How far the flat sits from the axis, walked along +X on the finished solid.

    ONE function for both sides of the fit, because the fit is one question and asking it two
    ways is how the two answers drift apart. Which side it is measuring is decided by the
    material at the axis rather than by an argument:

        material at the axis  ->  this is a ROD, so walk out until the material ENDS
        air at the axis       ->  this is a BORE, so walk out until the material BEGINS

    `measure_flat` cannot do this job. It reads planar faces whose normal is +X and takes the
    widest, which on a rod is the flat and on a PLATE with a D hole in it is the plate's own
    outside face: it answered 30.000 mm for the flat in a 30 mm block, which is a real number
    about the wrong feature, and those are the ones that get believed.
    """
    inside = _classifier(solid)
    started_in = inside(at[0], at[1], z)
    reach = min(max_r, solid.bounding_box().max.X - at[0] + 1.0)

    # SCAN FOR THE FIRST TRANSITION, then bisect inside that bracket. A plain bisection over
    # the whole reach needs the far end to be in the opposite state, and on a bore it is not:
    # walk far enough out of a hole in a plate and you are back in air, so the two ends agree
    # and a bisection concludes there is no flat. There are three transitions out there and
    # only the FIRST one is the fit.
    step = 0.05
    x = 0.0
    while x < reach:
        x2 = min(x + step, reach)
        if inside(at[0] + x2, at[1], z) != started_in:
            lo, hi = x, x2
            for _ in range(40):
                mid = (lo + hi) / 2.0
                if inside(at[0] + mid, at[1], z) == started_in:
                    lo = mid
                else:
                    hi = mid
                if hi - lo < tol:
                    break
            return (lo + hi) / 2.0
        x = x2
    return None


def bed_contact(solid, *, bed_tol=0.05):
    """Area actually touching the plate, in whatever pose the solid is handed over in."""
    from . import printability as PR
    return PR.bed_area(solid, bed_tol=bed_tol)


def lies_flat(solid, *, min_contact=8.0):
    """Will this part stay where it is put, or roll off the bed?

    A rod with no flat touches the plate along a LINE, which integrates to no area at all. That
    is the whole reason for the flat and it is measurable, so it is measured.
    """
    a = bed_contact(solid)
    return a >= min_contact, a


# ===========================================================================================
# The parts
# ===========================================================================================

def capped_pad(d, h, socket_d, socket_depth, *, pin_d=None, pin_z=None, pin_counterbore=None,
               flutes=0, flute_r=0.0, flute_depth=0.0, edge=0.0, top_chamfer=0.0,
               land_r0=None, land_r1=None, land_h=0.0, dome=0.0, cap_min=1.0):
    """A pinch pad closed on its touch face, with a blind socket in the other face.

    Local frame: the TOUCH FACE is at z = 0 and the part runs up to z = h, so the part is
    already in its print pose and `ORIENT` can be None. The socket opens at z = h and stops
    `h - socket_depth` short of the touch face.

    `edge` softens the touch face's rim. It is deliberately not a 45 degree chamfer: the pad
    grows outward as it rises off the plate, and at 45 degrees that face sits exactly on the
    printability limit where a sample either counts as an overhang or does not, depending on
    rounding. A 2.5:1 bevel is 21.8 degrees from vertical and is never in question.

    `land_r0/land_r1/land_h` raise a thrust land on the inner face. The part that spins rests on
    this ring rather than on the whole face, which cuts both the contact area and the radius the
    friction acts at.
    """
    if socket_depth >= h - cap_min:
        raise FitError(
            f"a socket {socket_depth:.2f} deep in a pad {h:.2f} tall leaves "
            f"{h - socket_depth:.2f} of cap, under the {cap_min:.2f} floor. "
            f"A socket that breaks through makes an open ring")
    if socket_d >= d - 2 * cap_min:
        raise FitError(f"socket {socket_d:.2f} in a pad {d:.2f} across leaves no wall")

    body = Pos(0, 0, h / 2) * Cylinder(radius=d / 2, height=h)

    if edge > 0:
        # Bevel at the touch face: cut the ring OUTSIDE a cone that opens from (d/2 - edge) at
        # the bed to d/2 at 2.5 * edge up.
        from build123d import Cone
        rise = 2.5 * edge
        knife = (Pos(0, 0, rise / 2) * Cylinder(radius=d, height=rise)
                 - Pos(0, 0, rise / 2) * Cone(bottom_radius=d / 2 - edge, top_radius=d / 2,
                                              height=rise))
        body -= knife

    if top_chamfer > 0:
        from build123d import Cone
        rise = top_chamfer
        knife = (Pos(0, 0, h - rise / 2) * Cylinder(radius=d, height=rise)
                 - Pos(0, 0, h - rise / 2) * Cone(bottom_radius=d / 2,
                                                  top_radius=d / 2 - top_chamfer, height=rise))
        body -= knife

    if land_h > 0:
        if land_r0 is None or land_r1 is None:
            raise FitError("a thrust land needs land_r0 and land_r1")
        land = (Pos(0, 0, h + land_h / 2) * Cylinder(radius=land_r1, height=land_h)
                - Pos(0, 0, h + land_h / 2) * Cylinder(radius=land_r0, height=land_h * 3))
        body += land

    if dome > 0:
        # Kept because the self-check uses it to show WHY a pad is better flat: a domed touch face printed face down touches the plate
        # at a point. The number is in the self-check, not in an opinion.
        #
        # The cap bulges DOWNWARD, out past the touch face, so the sphere's centre sits above
        # z = 0 at rr - dome and its lowest point lands on -dome. Parenthesised, because `&`
        # binds looser than `+` in Python and the first version of this line read as
        # (body + sphere) & cylinder, which sliced the pad down to a 2 mm disc.
        from build123d import Sphere
        rr = (d * d / 4 + dome * dome) / (2 * dome)
        cap_ball = Pos(0, 0, rr - dome) * Sphere(radius=rr)
        body = body + (cap_ball & (Pos(0, 0, -dome / 2) * Cylinder(radius=d / 2,
                                                                   height=dome * 2)))

    if flutes:
        if flute_r <= 0 or flute_depth <= 0:
            raise FitError("flutes need a radius and a depth")
        # STATE THE CUT AS A DEPTH AND MAKE IT BITE. A flute whose cutter
        # sits clear of the surface removes 0.0000 mm3 and nothing reports it. The cutter centre here is derived from the depth, and the
        # self-check measures the finished radius rather than trusting this line.
        ctr = d / 2 - flute_depth + flute_r
        for k in range(flutes):
            a = 360.0 * k / flutes
            body -= (Rot(Z=a) * Pos(ctr, 0, h / 2)
                     * Cylinder(radius=flute_r, height=h * 3))

    body -= Pos(0, 0, h - socket_depth / 2 + 0.001) * Cylinder(
        radius=socket_d / 2, height=socket_depth)

    if pin_d:
        if pin_z is None:
            raise FitError("a pin bore needs pin_z")
        body -= Pos(0, 0, pin_z) * Rot(Y=90) * Cylinder(radius=pin_d / 2, height=d * 2)
        if pin_counterbore:
            cb_d, cb_len = pin_counterbore
            body -= (Pos(d / 2 - cb_len / 2 + 0.001, 0, pin_z) * Rot(Y=90)
                     * Cylinder(radius=cb_d / 2, height=cb_len))

    cap = measure_cap(body)
    facts = {
        "cap": cap,
        "socket_depth": h - cap,
        "wall": (d - socket_d) / 2.0,
        "bed_area": bed_contact(body),
        "height": body.bounding_box().size.Z,
    }
    if cap < cap_min - 1e-6:
        raise FitError(
            f"the finished pad measures {cap:.3f} mm of cap on its axis, under the "
            f"{cap_min:.2f} floor. Measured, not derived: something else cut through it")
    return body, facts


def flatted_rod(d, length, flat_depth, *, cross=(), pin_d=None, pin_z=None, bore_d=None,
                z0=0.0, taper=0.0):
    """A rod with one chord flat along its whole length, so it lies down on the bed.

    Authored standing on +Z with the flat on +X, because `Rot(Y=90)` then lays the axis along
    +X and puts the flat face DOWN, and any cross bore authored along X stands up VERTICAL in
    that pose. A vertical hole in a lying rod needs no bridge at all, so the clocking of the
    flat and the clocking of the cross bores are the same decision, made once, here.

    `cross` is a list of (z, diameter). `bore_d` is the bore this rod has to run in, and giving
    it is what turns the returned facts from geometry into a fit.
    """
    if flat_depth < 0 or flat_depth >= d / 2:
        raise FitError(f"a flat of {flat_depth} on a rod of {d} is not a sliver, it is a cut")

    body = Pos(0, 0, z0 + length / 2) * Cylinder(radius=d / 2, height=length)
    if taper > 0:
        from build123d import Cone
        body = body & Pos(0, 0, z0 + length / 2) * Cone(
            bottom_radius=d / 2, top_radius=d / 2 - taper, height=length)

    if flat_depth > 0:
        # Everything outboard of the chord goes. Cut generously past the surface on three sides
        # and land decisively ON one plane, never tangent to the cylinder it is trimming.
        keep = d  # the slab is oversized in y and z on purpose
        body -= Pos(d / 2 - flat_depth + keep / 2, 0, z0 + length / 2) * Box(
            keep, d * 2, length * 3)

    for (cz, cd) in cross:
        body -= Pos(0, 0, cz) * Rot(Y=90) * Cylinder(radius=cd / 2, height=d * 3)
    if pin_d:
        if pin_z is None:
            raise FitError("a pin bore needs pin_z")
        body -= Pos(0, 0, pin_z) * Rot(Y=90) * Cylinder(radius=pin_d / 2, height=d * 3)

    r = d / 2.0
    width = measure_flat(body)
    predicted = 2.0 * math.sqrt(max(0.0, r * r - (r - flat_depth) ** 2)) if flat_depth else 0.0
    facts = {
        "flat_depth": flat_depth,
        "flat_width": width,
        "flat_width_predicted": predicted,
        "round_arc_deg": 360.0 - 2.0 * math.degrees(math.acos(
            min(1.0, (r - flat_depth) / r))) if flat_depth else 360.0,
        "length": length,
    }
    if bore_d is not None:
        nominal = bore_d / 2.0 - r
        facts["clearance_radial"] = nominal
        facts["slop_across_flat"] = nominal + flat_depth
        facts["slop_ratio"] = (nominal + flat_depth) / nominal if nominal > 1e-9 else float("inf")
    return body, facts


def pad_stem(d, h, *, stem_d, stem_len, flutes=0, flute_r=0.0, flute_depth=0.0, edge=0.0,
             top_break=0.0, land_r0=None, land_r1=None, land_h=0.0, break_steps=4):
    """A pinch pad with its post growing straight out of it, as ONE part.

    THE JOINT THIS REPLACES IS THE POINT. A pad that slips over the end of a post and is held
    by a pin is three parts and two fits where this is one part and none. A post
    engaged 4.30 mm in a 12 mm bore, 0.36 of a diameter, held by a 1.85 mm pin, is not enough.

    Local frame: the TOUCH FACE is at z = 0 and the part runs up, so it is already in its print
    pose and `ORIENT` can be None. That is the whole reason the pad is drawn this way round: the
    one surface a fingertip ever meets is the one the build plate makes, and a post standing on
    a 19 mm disc needs no support at any height that matters.

    `land_*` raise a thrust ring on the pad's face. Whatever spins rests on that ring rather
    than on the whole face, which cuts both the contact area and the radius friction acts at,
    and the LAND HEIGHT IS ALSO THE CLEARANCE between the pad's outer rim and that spinning
    part. 0.35 is too little to the eye, so choose it on purpose.

    `top_break` rounds the pad's own outer top edge. It faces up, so it is free at any radius.
    The touch face's edge is `edge` and is a 2.5:1 bevel instead, because the pad grows outward
    as it rises off the plate and at 45 degrees that face sits exactly on the printability limit.
    """
    from build123d import Cone
    from . import outline as ST

    if stem_len <= 0 or stem_d <= 0:
        raise FitError("a pad_stem needs a real stem")
    if land_h > 0 and (land_r0 is None or land_r1 is None):
        raise FitError("a thrust land needs land_r0 and land_r1")
    if land_h > 0 and land_r0 < stem_d / 2.0:
        raise FitError(
            f"a thrust land starting at {land_r0} is inside a stem {stem_d} across; it would "
            f"be buried in the post instead of standing on the pad")

    # THE FLUTES ARE IN THE SECTION, NOT DRILLED INTO IT. Twelve scallops cut with a cylinder
    # leave twelve ridges between them and every ridge has two edges where the cutter broke the
    # surface: 72 of them measured at 60 to 80 degrees, on the one part a hand ever
    # touches, against a rule that says anything a hand grips gets at least a 0.6 mm break. A
    # cosine section has the same flutes and no edges at all, so the pad's whole side wall is
    # tangent continuous from one lobe to the next.
    #
    # The depth is still stated as a depth: peak to valley is twice the amplitude, so a 0.9 mm
    # flute is amplitude 0.45, and the self-check measures the finished section rather than
    # trusting that line.
    if flutes:
        if flute_depth <= 0:
            raise FitError("flutes need a depth")
        section = ST.rosette(flutes, d / 2 - flute_depth / 2.0, flute_depth / 2.0, samples=6)
    else:
        section = ST.disc(d / 2)

    # The pad's body goes through the same machinery as every plate edge, so its rim matches.
    if top_break > 0:
        body = ST.plate(section, 0.0, h, top=top_break, bottom=0.0, steps=break_steps)
    else:
        body = extrude(Plane.XY * section, amount=h)

    if edge > 0:
        rise = 2.5 * edge
        body -= (Pos(0, 0, rise / 2) * Cylinder(radius=d, height=rise)
                 - Pos(0, 0, rise / 2) * Cone(bottom_radius=d / 2 - edge, top_radius=d / 2,
                                              height=rise))

    if land_h > 0:
        # THE LAND GETS ITS EDGES BROKEN TOO, on both sides, and the break is smaller than the
        # usual radius on purpose: it is bounded by the land's own height, not by taste. At
        # 0.8 tall a 0.6 round would leave 0.2 mm of side wall, so it takes a third of its
        # height instead, which still leaves 1.2 of the 1.8 mm ring as flat bearing face.
        #
        # It is worth doing rather than excusing. A thrust ring IS a seating face, which may
        # stay square, but this one has a rotor turning on it: a knife edge
        # at the rim is the first thing to burr over and the burr is what the rotor then rides
        # on. A broken edge there is smoother running, not only a tidier photograph.
        lb = min(land_h / 3.0, ST.EDGE)
        ring = ST.disc(land_r1) - ST.disc(land_r0)
        body += ST.plate(ring, h, land_h, top=lb, bottom=0.0, steps=break_steps)

    body += Pos(0, 0, h + stem_len / 2) * Cylinder(radius=stem_d / 2, height=stem_len)

    facts = {
        "pad_h": h,
        "land_h": land_h,
        "rim_clearance": land_h,
        "stem_len": stem_len,
        "height": body.bounding_box().size.Z,
        "bed_area": bed_contact(body),
    }
    return body, facts


def d_bore(d, flat_depth, length, *, clr=0.0, flat_clr=None, z=0.0, at=(0.0, 0.0), axis="Z",
           flat_deg=0.0):
    """A bore shaped like the rod that goes in it: a circle with the same chord off it.

    A flatted pin in a round hole can turn, so the hole takes the pin's own shape.

    WHERE THIS GOES AND WHERE IT MUST NOT. If the
    thing spins, its hole is round, because a D bore on a D post cannot turn. So

        a pinion turning on its axle pin, a rotor journalling on a post   ROUND, always
        that same axle pin held in the spider, a pad on a post, any pin   D, always

    and the test is not what the part is, it is whether it TURNS on that feature. The same
    3 mm pin is round at one end of its life and a D at the other.

    Returned as a CUTTER to subtract, in the same frame idiom as `flatted_rod`: the flat is
    authored on +X so a rod laid down by `Rot(Y=90)` puts its own flat on the bed and every
    cross feature lines up without anybody having to think about clocking twice.

    `clr` is DIAMETRAL and grows the round part. `flat_clr` is the perpendicular air between
    the two FLATS, and it defaults to `clr / 2` so the bore is the rod's own profile grown
    evenly on every side. Growing only the radius and leaving the flat on the rod's own chord
    plane makes the two flats coincident, which is a face-to-face fit that has to be forced
    together, and the self-check builds that mistake on purpose to show what it measures.

    IT IS SEPARATE FROM `clr` BECAUSE ON A KEY IT HAS TO BE. What a flat on a post stops from
    turning can rock until metal meets metal, and how far is set by the air across that flat,
    not by the fit on the round part. On one 12 mm post, 0.15 rocked
    19.8 degrees, which is a rattle and not a key; at 0.10 it binds at 5. The round part still
    wants its full 0.20 so it slides on. One number cannot be both.
    """
    if flat_depth < 0 or flat_depth >= d / 2:
        raise FitError(f"a flat of {flat_depth} on a {d} bore is not a chord, it is a cut")
    if length <= 0:
        raise FitError("a bore needs a positive length")
    if flat_clr is None:
        flat_clr = clr / 2.0

    r = (d + clr) / 2.0
    cut = Cylinder(radius=r, height=length)
    if flat_depth > 0:
        # Everything outboard of the chord comes back OUT of the cutter, so the cutter is a D
        # and the hole it leaves is a D. The slab is oversized on three sides and lands
        # decisively on ONE plane, never tangent to the cylinder it is trimming.
        keep = d * 2
        plane_x = d / 2.0 - flat_depth + flat_clr
        if plane_x >= r:
            raise FitError(
                f"a flat {flat_depth:.3f} deep with {flat_clr:.3f} of air sits at "
                f"{plane_x:.3f}, outside a bore of radius {r:.3f}: the D never touches the "
                f"hole and this bore is round")
        cut -= Pos(plane_x + keep / 2.0, 0, 0) * Box(keep, d * 4, length * 3)

    if flat_deg:
        cut = Rot(Z=flat_deg) * cut
    if axis == "X":
        cut = Rot(Y=90) * cut
    elif axis == "Y":
        cut = Rot(X=-90) * cut
    elif axis != "Z":
        raise FitError(f"axis is X, Y or Z, got {axis!r}")
    return Pos(at[0], at[1], z) * cut


def retaining_pin(d, length, flat_depth, *, head_d=None, head_len=0.0, bore_d=None):
    """The printed replacement for a filament offcut, with an optional head.

    A headless pin in a through hole is a pin that can walk out of either end. A head at one end
    and a counterbore to sit it in makes it a fastener: it goes in one way, it stops flush, and
    it is obvious which way it comes out again. It also costs nothing to print, because lying
    down the head is a 3 mm disc on its side and the overhang under it reaches 1.2 mm.
    """
    body, facts = flatted_rod(d, length, flat_depth, bore_d=bore_d)
    if head_d:
        if head_len <= 0:
            raise FitError("a head needs a length")
        head = Pos(0, 0, head_len / 2) * Cylinder(radius=head_d / 2, height=head_len)
        if flat_depth > 0:
            head -= Pos(d / 2 - flat_depth + head_d / 2, 0, head_len / 2) * Box(
                head_d, head_d * 2, head_len * 3)
        body += head
        facts["head_d"] = head_d
        facts["head_len"] = head_len
    facts["volume"] = body.volume
    return body, facts


# ===========================================================================================
# The snap joint · a fastener that is not a fastener
# ===========================================================================================
# A pad that slips
# over a post and is held by a cross pin needs the pin printed, found, and pushed through a hole
# you cannot see, and it can walk back out. A spigot that clicks into a socket needs none of
# that, cannot fall out, and is buried where nothing can catch it.
#
# WHY THE BEAD IS SMALL. A finger is a cantilever of length `length` and thickness `wall` that
# has to deflect by `bead` to go on, and the surface strain of doing that is
#
#     strain = 3 * wall * bead / (2 * length^2)
#
# PLA yields around 2 per cent. A 0.5 bead on a short finger walks straight past that and the
# joint goes on ONCE, whitening as it goes, and never grips again. 0.3 on a 6 mm finger is
# 1.5 per cent.
#
# WHY TWO SLOTS AND NOT FOUR. Four fingers are each half as wide, so each is weaker, but they
# all still have to bend through the same bead. Four buys nothing in compliance, because
# compliance is set by wall and length, and it throws away hoop strength that is holding the
# joint together. Two is the answer at this size.

# Design at 0.7 x yield: printed PLA allows about 0.9 per cent. Two per cent is where solid PLA
# yields, and a joint designed to that goes on once.
SNAP_STRAIN_LIMIT = 0.009


def snap_strain(wall, bead, length):
    """Surface strain a snap finger sees going on. The number that decides every other number."""
    if wall <= 0 or length <= 0:
        raise FitError("a snap finger needs a positive wall and length")
    return 3.0 * wall * bead / (2.0 * length ** 2)


def snap_spigot(d, length, *, wall, bead, slots=2, slot_w=1.4, groove_z=None, lead=1.0,
                root=0.8, z=0.0):
    """The MALE half: a split, barbed spigot standing up from `z` on +Z.

    `groove_z` is the bead centre measured up from `z`, so a caller sets the same number on both
    halves and they meet. Defaults to 60 per cent of the way up, which is where it wants to be.

    THE SLOTS STOP `root` SHORT OF THE BASE, and that is not tidiness. Run them all the way down
    and the spigot is no longer a spigot: it is two loose fingers with nothing joining them, and
    it comes back as a ShapeList of two solids. The version this was lifted from got away with it
    because it was always fused onto a pad, so the pad was the collar. Standing on its own it
    fell apart, which the self-check now catches. A rooted finger is also better engineering: a
    slot that dies into the parent puts its stress riser wherever the parent happens to end.

    THE FREE LENGTH RUNS ROOT TO BEAD, NOT ROOT TO TIP. A snap finger is a cantilever loaded
    where the bead touches, so the lever arm in eps = 3.t.Y / (2.L^2) is the distance from the
    root to the BEAD. This used `length - root`, which is only the same thing when the bead sits
    at the very tip. `groove_z` defaults to 60 per cent of the way up, so the usual case
    understates the arm by 1/0.6 and the strain by (1/0.6)^2 -- a factor of 2.8.
    One joint read 1.66 per cent that way and was 5.74, in a material that allows 0.9.
    """
    if d <= 0 or length <= 0:
        raise FitError(f"a snap spigot needs a positive size, got d {d} length {length}")
    if wall >= d / 2:
        raise FitError(f"a wall of {wall} on a spigot {d} across leaves no bore to flex into")
    if root < 0 or root >= length:
        raise FitError(f"a root of {root} on a {length} spigot leaves no finger")
    if groove_z is None:
        groove_z = 0.6 * length
    if groove_z + 1.0 > length:
        raise FitError(f"the groove at {groove_z} runs off the end of a {length} spigot")
    if groove_z <= root:
        raise FitError(
            f"the bead at {groove_z} sits on the solid collar below {root}, so nothing can flex")

    free = groove_z - root          # root to BEAD; see the note above
    s = snap_strain(wall, bead, free)
    if s > SNAP_STRAIN_LIMIT:
        raise FitError(
            f"this snap finger has to strain {100 * s:.2f} % to go on and PLA does not come "
            f"back from that. Lengthen the finger, thin the wall, or shrink the bead.")

    r_out, r_in = d / 2.0, d / 2.0 - wall
    body = Pos(0, 0, z + length / 2) * Cylinder(radius=r_out, height=length)

    # THE BEAD, AND WHY IT IS A CONE UNDERNEATH RATHER THAN A DISC.
    #
    # A plain disc has a flat annular UNDERSIDE, and these parts print with the spigot standing
    # up, so that underside is an unsupported island pointing straight down. It cost 5.43 mm2 on
    # one pad and 4.49 on the other and the gate refused all of them. Ramping the lower face at
    # 45 degrees makes it carry itself.
    #
    # It is also the right face to give away. Pull-out is resisted by the bead's TOP face, so
    # that one stays square and does the work; the bottom face only has to get the spigot in.
    # NOTE THE HALF HEIGHTS. build123d centres a Cylinder and a Cone ON their position, it does
    # not base them there. Writing these as if they were based put the bead's full width band
    # 0.15 mm above the socket's groove, and the two then overlapped by 0.62 mm3 at the seated
    # position. The self-check caught it; nothing else would have until it was printed.
    #
    # The bead occupies exactly [groove_z, groove_z + 2*bead]: a 45 degree ramp, then a flat.
    body += Pos(0, 0, z + groove_z + bead / 2) * Cone(
        bottom_radius=r_out, top_radius=r_out + bead, height=bead)
    body += Pos(0, 0, z + groove_z + 1.5 * bead) * Cylinder(radius=r_out + bead, height=bead)

    # Lead-in nose so it starts by hand rather than by hammer.
    if lead > 0:
        body -= Pos(0, 0, z + length - lead / 2) * (
            Cylinder(radius=r_out + bead + 1.0, height=lead)
            - Cone(bottom_radius=r_out + bead, top_radius=r_out - lead * 0.4, height=lead))

    # Bore and slots LAST, so every feature above is one solid before it is split. Both start at
    # the top of the collar, so the collar stays whole.
    cut_h = length - root + 1.0
    body -= Pos(0, 0, z + root + cut_h / 2) * Cylinder(radius=r_in, height=cut_h)
    # `slots` MEANS FINGERS. A slot cut as a box straight THROUGH the spigot is already two slots,
    # so `slots=2` would make four fingers, each with half the hoop material of two.
    #
    # Each slot is now a HALF slot, from the axis outward, so n slots make n fingers.
    for k in range(slots):
        body -= (Rot(Z=360.0 * k / slots) * Pos(d * 0.75, 0, z + root + cut_h / 2)
                 * Box(d * 1.5, slot_w, cut_h))
    return body, {"d": d, "length": length, "wall": wall, "bead": bead, "root": root,
                  "free": free, "groove_z": groove_z, "strain": s, "slots": slots}


def snap_socket(d, length, *, bead, clr=0.20, groove_z=None, z=0.0, lead=0.0,
                down=False, groove_h=None):
    """The FEMALE half, as a CUTTER. Subtract it from whatever the socket lives in.

    Same `groove_z` convention as `snap_spigot`, measured up from `z`, so the two meet.
    """
    if groove_z is None:
        groove_z = 0.6 * length
    r = (d + clr) / 2.0
    depth = length + 0.4                      # a little deeper than the spigot is long

    # `down` opens the socket DOWNWARD from z instead of upward, and it exists because of print
    # support rather than convenience. Mirroring an upward socket with a 180 degree turn also
    # mirrors the cone that makes the groove's roof self-supporting, so the cone ends up on the
    # underside where it does nothing and the roof goes back to being a flat downward annulus.
    # On a 4.4 mm joint that is 7.07 mm2 of island. Built this way the cone
    # stays on the world-upper side of the groove, which is the side that has to carry itself.
    if down:
        cut = Pos(0, 0, z - depth / 2) * Cylinder(radius=r, height=depth)
        gz = z - groove_z
        # `groove_h` TIGHTENS THE GROOVE, and the default keeps the old full 2*bead band.
        #
        # The bead is a 45 degree ramp over `bead` and then a flat over `bead`, so only the far
        # HALF of that band is at full diameter. A groove cut the whole 2*bead tall therefore
        # leaves `bead` of daylight above the bead's flat, and that daylight is axial slack: the
        # joint has to be pulled that far before anything touches. With a 0.55 bead
        # that is 0.55 mm: the two halves rattle by that much before the snap takes any load.
        #
        # Anchored at the BOTTOM of the band either way, so passing 2*bead reproduces the old
        # geometry exactly and nothing that already depends on it moves.
        # AND THE CONE MOVES DOWN WITH IT. Shortening the groove alone does not work and the
        # first attempt proved it: the band the bead needs is 2*bead tall, but only its far
        # HALF is at full diameter -- the near half is the 45 degree ramp. Cut the cylinder
        # short and leave the cone where it was and the ramp is squeezed, which measured as
        # 0.825 mm3 of interference with the joint fully SEATED. The parts would not go
        # together at all.
        #
        # What removes the slack is putting the cone directly on top of the shortened groove,
        # so the socket's ramp lands on the bead's ramp instead of half a millimetre above it.
        _gh = 2 * bead if groove_h is None else groove_h
        cut += Pos(0, 0, gz - 2 * bead + _gh / 2) * Cylinder(radius=r + bead, height=_gh)
        _cone_z0 = gz if groove_h is None else (gz - 2 * bead + _gh)
        cut += Pos(0, 0, _cone_z0 + bead / 2) * Cone(
            bottom_radius=r + bead, top_radius=r, height=bead)
        if lead > 0:
            cut += Pos(0, 0, z - lead / 2) * Cone(
                bottom_radius=r, top_radius=r + lead * 0.5, height=lead)
        return cut, {"d": d, "bore_r": r, "depth": depth, "groove_z": groove_z, "bead": bead}

    if groove_h is not None:
        raise FitError(
            "groove_h is only worked out for a socket that opens DOWNWARD. The two senses "
            "retain on opposite faces of the bead, so the tight groove anchors at opposite "
            "ends, and guessing which would be how a joint ends up loose in the one direction "
            "nobody measured.")
    cut = Pos(0, 0, z + depth / 2) * Cylinder(radius=r, height=depth)
    # The groove must be full width for the WHOLE height of the bead, and the cone that makes its
    # roof self-supporting goes ABOVE that, not through it. Putting the cone inside the bead's own
    # band is what the self-check caught: the socket was closing back down while the bead was
    # still at full diameter, and the two overlapped by 0.42 mm3 at the seated position.
    #
    # The bead's profile is a 45 degree ramp over `bead` and then a flat over `bead`, so the band
    # that has to stay clear is 2 * bead tall.
    # Same half heights as the spigot, for the same reason. Full width across exactly the band
    # the bead occupies, [groove_z, groove_z + 2*bead], and the self-supporting roof cone ABOVE
    # that band rather than inside it.
    cut += Pos(0, 0, z + groove_z + bead) * Cylinder(radius=r + bead, height=2 * bead)
    cut += Pos(0, 0, z + groove_z + 2.5 * bead) * Cone(
        bottom_radius=r + bead, top_radius=r, height=bead)
    if lead > 0:
        cut += Pos(0, 0, z + lead / 2) * Cone(
            bottom_radius=r + lead * 0.5, top_radius=r, height=lead)
    return cut, {"d": d, "bore_r": r, "depth": depth, "groove_z": groove_z, "bead": bead}



# ===========================================================================================
# Face key · the dog clutch that stops two stacked parts turning on each other
# ===========================================================================================

def face_key(n, r0, r1, h, arc_deg, *, z=0.0, up=True, clr=0.0, lead=0.0, phase_deg=0.0):
    """`n` lugs standing off a flat face, or the notches that take them. ONE function, both.

    A face coupling for a stack of pieces threaded on one shaft: a round
    shaft in a round bore transmits no torque at all.

    CALL IT TWICE FROM ONE SET OF NUMBERS. `clr=0` returns the LUGS, to be added to the part
    that carries them. A clearance returns the NOTCHES, to be subtracted from the part they go
    into. That is deliberate and the rule is general: a cutter has to be the moving part's own outline grown by the fit, point for point,
    or the two drift and the joint fouls somewhere nobody drew.

    THE CLEARANCE IS TAKEN AT `r0`, not at the mean radius. A lug's flanks are radial lines, so
    a fixed angular growth opens a gap that widens with radius: sized at the mean it is TIGHT
    at the inner end, which is the end that has to go in first. Sized at r0 the flank gap is
    never less than `clr` anywhere, and `facts` reports what it actually is at both ends.

    `lead` chamfers the lug's whole tip, which does two jobs for one number: it lets three lugs
    find three notches without being aimed, and it takes the flat top off a tooth that would
    otherwise print as a ledge. Leave it at 0 on the notch: a plain prismatic pocket is the
    safest boolean there is, and a chamfered tooth self centres into a square hole perfectly
    well. It is how a real dog clutch is cut.

    `up` builds from `z` upward; False builds downward from `z`, for the half that hangs off
    the underside of a knob. The geometry is mirrored rather than rotated, so a lead chamfer
    stays on the tip at both ends instead of ending up on the root at one of them.

    Returns `(solid, facts)`. `facts["flank_gap"]` is (at r0, at r1) and is 0 for lugs.
    """
    from . import outline as ST

    if n < 2:
        raise FitError("a face key with fewer than two lugs is a peg, not a key")
    if r1 <= r0:
        raise FitError(f"a face key needs r1 {r1} > r0 {r0}")
    if h <= 0:
        raise FitError("a face key needs a real height")
    pitch = 360.0 / n
    if not 0 < arc_deg < pitch:
        raise FitError(
            f"{n} lugs of {arc_deg} deg on a {pitch:.1f} deg pitch leave no material between "
            f"them; the notches would join into one groove and key nothing")

    # Grown in plan by the fit, radially on both faces and angularly at the inner radius.
    d_deg = math.degrees(clr / r0) if clr else 0.0
    a0, a1 = r0 - clr, r1 + clr
    half = arc_deg / 2.0 + d_deg
    if a0 <= 0:
        raise FitError(f"the clearance {clr} eats the key's inner radius {r0}")
    if 2 * half >= pitch:
        raise FitError(
            f"grown by {clr}, a {arc_deg} deg notch spans {2 * half:.1f} deg of a "
            f"{pitch:.1f} deg pitch and the notches run into each other")

    sector = ST.ring_arc(a0, a1, -half, half)

    if lead <= 0:
        one = extrude(Plane.XY.offset(z if up else z - h) * sector, amount=h)
    else:
        # THE LEAD IS A LOFT, AND IT IS ON THE FLANKS ONLY. Both halves of that are the result
        # of a measurement rather than a preference.
        #
        # A CHAMFER ON THE TIP DOES NOT SURVIVE TESSELLATION. Breaking all four edges of a
        # sector's tip face puts four chamfer faces into four corners, and OCC leaves slivers
        # where they meet: a part of 1819.500 mm3 round-tripped through
        # STEP at -0.0000 and exported an **STL with 36 holes in it**. Isolated by building
        # the same part three ways -- chamfered 24 to 36 holes, lead removed WATERTIGHT, lug
        # buried deeper still broken -- so it is the chamfer, not the fuse under it. A part can
        # be perfect in memory and not be a mesh, and only `check_delivery` ever looks.
        #
        # AND THE RADII DO NOT NEED A LEAD ANYWAY. These lugs sit on a bore that is already
        # concentric to a tenth, so radial alignment is not the problem a lead-in solves; what
        # a hand cannot do is CLOCK three lugs onto three notches. Tapering the flanks and
        # leaving the radii alone puts the help exactly where the misalignment is, and it keeps
        # the tip its full width across the wall instead of pinching it to a rib the nozzle
        # cannot lay down.
        if lead >= h:
            raise FitError(f"a {lead} lead on a {h} lug is the whole tooth")
        d_tip = math.degrees(lead / ((a0 + a1) / 2.0))
        if half - d_tip <= 0.5 * half:
            raise FitError(
                f"a {lead} lead takes more than half of a {arc_deg} deg lug's flank away")
        tip_face = ST.ring_arc(a0, a1, -(half - d_tip), half - d_tip)
        z_full = h - lead
        # ONE RULED LOFT THROUGH THREE SECTIONS, not a prism fused to a taper. Extruding the
        # prism and adding the loft on top hands back a ShapeList: the two share exactly one
        # face and OCC declines to make them one solid, which is the same coincident-surface
        # refusal that puts holes in a mesh. Ruled through all three sections is one solid by
        # construction, and the first pair rules into a straight prism.
        zs = ([(z, sector), (z + z_full, sector), (z + h, tip_face)] if up else
              [(z - h, tip_face), (z - z_full, sector), (z, sector)])
        one = loft([Plane.XY.offset(zz) * sk for zz, sk in zs], ruled=True)

    # ROTATED INTO PLACE, never translated. Every one of these is a surface of revolution about
    # the part's own axis, and the seam trap in `gears._seam_note`
    # is exactly what happens when a revolved shape is moved instead of turned.
    body = Rot(Z=phase_deg) * one
    for k in range(1, n):
        body = body + Rot(Z=phase_deg + pitch * k) * one

    facts = {
        "n": n,
        "pitch_deg": pitch,
        "arc_deg": arc_deg,
        "r0": a0,
        "r1": a1,
        "h": h,
        "wall": a1 - a0,
        "flank_gap": (r0 * math.radians(d_deg), r1 * math.radians(d_deg)),
        "chord": 2 * ((r0 + r1) / 2.0) * math.sin(math.radians(half)),
        # A COMPOUND OF DISJOINT LUGS ANSWERS `.volume`; a ShapeList does not, and which one
        # comes back depends on how the pieces were built. Sum the solids and it cannot matter.
        "volume": sum(q.volume for q in body.solids()),
    }
    return body, facts

# ===========================================================================================
# Self-check
# ===========================================================================================

def _self_check():
    from . import printability as PR

    fails = []

    def want(good, label, evidence=""):
        print(f"[{'  ok  ' if good else ' FAIL '}] {label}" + (f"   {evidence}" if evidence else ""),
              flush=True)
        if not good:
            fails.append(label)

    print("FITTINGS self-check")
    print()
    print("--- capped pad " + "-" * 61)

    pad, f = capped_pad(19.0, 6.0, socket_d=12.2, socket_depth=4.6, pin_d=1.95, pin_z=3.0,
                        flutes=12, flute_r=1.6, flute_depth=0.9, edge=0.6, top_chamfer=0.5,
                        land_r0=6.4, land_r1=8.2, land_h=0.35)
    ok_p, rp = PR.check_part("capped pad", pad, verbose=False)
    want(ok_p and f["cap"] > 1.0,
         "a capped pad prints touch face DOWN with no island at all",
         f"cap {f['cap']:.3f} mm measured on the axis, islands {rp['island_area']:.2f} mm2, "
         f"bed {f['bed_area']:.1f} mm2")

    # THE POSE IS THE DESIGN. Same solid, turned over.
    upside = Pos(0, 0, -pad.bounding_box().max.Z) * (Rot(X=180) * pad)
    ok_u, ru = PR.check_part("pad, socket down", upside, verbose=False)
    want((not ok_u) and ru["island_area"] > 50.0,
         "the SAME pad printed socket down is a big island, so the pose is doing the work",
         f"touch face down {rp['island_area']:.2f} mm2, socket down "
         f"{ru['island_area']:.2f} mm2 of unsupported roof")

    # The flutes have to BITE.
    plain, _ = capped_pad(19.0, 6.0, socket_d=12.2, socket_depth=4.6)
    want(PR.precise_volume(plain) - PR.precise_volume(pad) > 100.0,
         "the flutes actually remove material, measured against an unfluted pad",
         f"{PR.precise_volume(plain) - PR.precise_volume(pad):.1f} mm3 taken out by "
         f"12 flutes, edge bevel and chamfer")

    print()
    print("--- negative controls, every one MUST fail its check " + "-" * 23)

    broke = False
    try:
        capped_pad(19.0, 6.0, socket_d=12.2, socket_depth=5.6)
    except FitError:
        broke = True
    want(broke, "a socket deeper than the pad minus its cap is REFUSED",
         "5.6 deep in a 6.0 pad leaves 0.4 of cap, under the 1.0 floor")

    # And the measurement, not just the assert: force a socket through from the other side and
    # confirm measure_cap reads 0. An argument check can be fooled; the axis walk cannot.
    holed = pad - Pos(0, 0, 3.0) * Cylinder(radius=3.0, height=12.0)
    want(measure_cap(holed) == 0.0,
         "a cap drilled through afterwards MEASURES 0, however it was argued for",
         f"measure_cap reads {measure_cap(holed):.3f} mm on a pad that has been bored through")

    print()
    print("--- rods that lie down · posts and pins " + "-" * 18)
    print("    THE RULE: on a JOURNAL or a GUIDE the flat may not exceed the radial clearance")
    print("    it is cut into, so the worst slop across the flat stays inside twice the fit the")
    print("    part already has. A retaining pin is neither: nothing turns on it and nothing")
    print("    slides on it, so its flat costs rattle in a hole and nothing else.")
    print()

    ROD_BED_MIN = 8.0
    for name, dia, length, flat, bore, role in (
            ("post 12", 12.0, 36.0, 0.18, 12.4, "journal"),
            ("axle pin 2.8", 2.8, 19.0, 0.15, 3.2, "journal"),
            ("pin 1.85", 1.85, 19.0, 0.12, 1.95, "retainer"),
            ("post 3", 3.0, 47.2, 0.12, 3.25, "guide"),
            ("post 6", 6.0, 14.6, 0.14, 6.3, "journal"),
            ("post 4", 4.0, 26.0, 0.14, 4.3, "journal")):
        rod, rf = flatted_rod(dia, length, flat, bore_d=bore)
        lying = Rot(Y=90) * rod
        lying = Pos(0, 0, -lying.bounding_box().min.Z) * lying
        flat_ok, area = lies_flat(lying, min_contact=ROD_BED_MIN)
        ok_r, rr = PR.check_part(name, lying, verbose=False)
        ratio_ok = rf["slop_ratio"] <= 2.0 or role == "retainer"
        good = (flat_ok and ok_r and ratio_ok
                and abs(rf["flat_width"] - rf["flat_width_predicted"]) < 0.02)
        print(f"[{'  ok  ' if good else ' FAIL '}] {name:<22} {role:<9} flat {flat:.2f} -> "
              f"{rf['flat_width']:5.2f} wide, {rf['round_arc_deg']:5.1f} deg round, "
              f"bed {area:6.1f} mm2, slop {rf['clearance_radial']:.3f} -> "
              f"{rf['slop_across_flat']:.3f} (x{rf['slop_ratio']:.2f})")
        if not good:
            fails.append(name)

    # THE RULE HAS TO BITE. Same post, same bore, a flat one notch past the clearance.
    _r, over = flatted_rod(12.0, 36.0, 0.30, bore_d=12.4)
    want(over["slop_ratio"] > 2.0,
         "the ratio rule REJECTS the 0.30 flat that was first chosen for the 12 mm post",
         f"0.30 on a 0.200 radial clearance is x{over['slop_ratio']:.2f}; "
         f"0.18 is x{1.0 + 0.18 / 0.2:.2f} and that is the one shipped")

    print()
    print("--- negative controls on the flat " + "-" * 42)

    rod0, _ = flatted_rod(12.0, 36.0, 0.0)
    lying0 = Rot(Y=90) * rod0
    lying0 = Pos(0, 0, -lying0.bounding_box().min.Z) * lying0
    flat0, area0 = lies_flat(lying0)
    rod1, _ = flatted_rod(12.0, 36.0, 0.18)
    lying1 = Rot(Y=90) * rod1
    lying1 = Pos(0, 0, -lying1.bounding_box().min.Z) * lying1
    _f1, area1 = lies_flat(lying1)
    want(not flat0,
         "a rod with NO flat does not lie flat: it touches along a line and rolls",
         f"{area0:.3f} mm2 of bed contact against {area1:.1f} mm2 for the same rod "
         f"with a 0.18 flat")

    _rod, deep = flatted_rod(2.8, 19.0, 0.45, bore_d=3.2)
    want(deep["slop_ratio"] > 3.0,
         "a flat DEEPER than the clearance is reported as a rocking fit, with the number",
         f"0.45 on a 2.8 pin in a 3.2 bore: 0.200 radial becomes "
         f"{deep['slop_across_flat']:.3f}, {deep['slop_ratio']:.1f} times the clearance")

    # A dome on the touch face is the reason the shipped pads are FLAT, and it is a
    # measurement rather than a preference. Judged as a ratio: `bed_area` samples each face on
    # a grid and apportions its area, so on a barely curved sphere it reads high. The exact
    # figure is smaller still. A 1.2 mm dome on a 19 mm pad is a sphere of radius 38.2, and the
    # cap of it that sits within one bed tolerance of the lowest point has a radius of
    # sqrt(2 * 38.2 * 0.05) = 1.95 mm, so 12 mm2 of real contact holding a 6 mm tall part.
    domed, df = capped_pad(19.0, 6.0, socket_d=12.2, socket_depth=4.6, dome=1.2)
    want(df["bed_area"] < 0.25 * f["bed_area"],
         "a DOMED touch face barely touches the plate, which is why the pads are flat",
         f"dome 1.2 mm: {df['bed_area']:.1f} mm2 sampled against {f['bed_area']:.1f} flat, "
         f"a {f['bed_area'] / df['bed_area']:.1f}x drop, and the exact cap is 12 mm2")

    print()
    print("--- the pad with its post ON it, which is the joint that is no longer there " + "-" * 1)
    from . import outline as ST

    STEM_D, STEM_L, LAND_H = 12.0, 14.5, 0.8
    stem, sf = pad_stem(19.0, 6.0, stem_d=STEM_D, stem_len=STEM_L,
                        flutes=12, flute_depth=0.9, edge=0.6, top_break=ST.GRIP,
                        land_r0=6.4, land_r1=8.2, land_h=LAND_H)
    ok_s, rs = PR.check_part("pad_stem", stem, verbose=False)
    want(ok_s and len(stem.solids()) == 1,
         "a pad with its post on it prints touch face DOWN with no support anywhere",
         f"{stem.bounding_box().size.Z:.2f} mm tall on a {sf['bed_area']:.1f} mm2 footprint, "
         f"islands {rs['island_area']:.2f} mm2, {len(stem.solids())} solid")

    # THE RIM CLEARANCE IS THE LAND'S HEIGHT, so it is measured. Walk
    # the pad's own rim upward on the finished solid and find where the material stops, rather
    # than trusting the argument that was passed in.
    # Probed at r 8.6, on the FLAT part of the pad's top face: outboard of the land at 8.2 and
    # inboard of where the 0.8 top break starts pulling the rim in. At r 9.0 the probe lands on
    # the break's own curve and reads 5.94, which is a true measurement of the wrong place.
    rim_top = measure_cap(stem, x=8.6, y=0.0)
    want(abs(rim_top - 6.0) < 0.05 and abs(sf["rim_clearance"] - LAND_H) < 1e-9,
         "the pad's RIM stops a full land height below whatever rides on the land",
         f"material at r 8.6 ends at {rim_top:.3f} mm, and the land stands to "
         f"{6.0 + LAND_H:.2f}, so the rim clears by {LAND_H:.2f}")

    # THE FLUTES ARE IN THE SECTION. A drilled scallop leaves an edge where the cutter broke
    # the surface; a cosine section has none. Measured on the finished solid, not on the plan.
    plain, _pf = pad_stem(19.0, 6.0, stem_d=STEM_D, stem_len=STEM_L, edge=0.6)
    want(PR.precise_volume(plain) > PR.precise_volume(stem),
         "and its twelve flutes really take material away",
         f"{PR.precise_volume(plain) - PR.precise_volume(stem):.1f} mm3 of flute cut")

    # NEGATIVE CONTROL: a thrust land that would sit inside its own post is refused, because it
    # would not be a bearing at all, it would be a step buried in the column.
    buried = False
    try:
        pad_stem(19.0, 6.0, stem_d=12.0, stem_len=10.0, land_r0=4.0, land_r1=8.2, land_h=0.8)
    except FitError:
        buried = True
    want(buried, "a thrust land starting inside the post is refused",
         "r 4.0 on a 12 mm post is not a ring standing on the pad, it is a buried step")

    print()
    print("--- the D bore, and the one question it has to answer " + "-" * 22)
    print("    The rule: if it spins, the hole is round. So a D bore")
    print("    has to KEY and a round bore has to FREE, and both halves are measured here by")
    print("    turning the rod inside the hole and asking where metal first meets metal.")
    print()

    from build123d import Axis

    D, FLAT, CLR, PLATE_T = 12.0, 0.18, 0.20, 8.0
    rod_d, _rf = flatted_rod(D, PLATE_T * 3, FLAT, z0=-PLATE_T)
    block = Pos(0, 0, PLATE_T / 2) * Box(30, 30, PLATE_T)

    keyed = block - d_bore(D, FLAT, PLATE_T * 3, clr=CLR, z=PLATE_T / 2)
    freed = block - d_bore(D, 0.0, PLATE_T * 3, clr=CLR, z=PLATE_T / 2)

    def binds_at(hole):
        """First angle at which the rod meets the hole's wall, in degrees."""
        for deg in (1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 40, 60, 90):
            hit = hole & rod_d.rotate(Axis.Z, float(deg))
            v = PR.precise_volume(hit) if hit is not None and hit.solids() else 0.0
            if v > 0.001:
                return deg
        return None

    key_at = binds_at(keyed)
    free_at = binds_at(freed)
    want(key_at is not None and key_at <= 8 and free_at is None,
         "a D bore KEYS the rod inside 8 degrees and a round bore never keys it at all",
         f"D bore: first metal at {key_at} deg. Round bore: free through a full "
         f"{'90' if free_at is None else free_at} degrees, which is what a rotor needs")

    # THE FIT ITSELF, measured on both solids at the same height rather than argued for. The
    # rod's flat plane and the bore's flat plane must be `clr / 2` apart, because the bore is
    # the rod's profile grown evenly on every side.
    f_rod = flat_at(rod_d, z=PLATE_T / 2)
    f_hole = flat_at(keyed, z=PLATE_T / 2)
    want(f_rod is not None and f_hole is not None
         and abs((f_hole - f_rod) - CLR / 2.0) < 0.01,
         "and the bore's flat stands off the rod's by exactly half the clearance",
         f"rod flat at {f_rod:.3f} from the axis, bore flat at {f_hole:.3f}, "
         f"{f_hole - f_rod:+.3f} of air where {CLR / 2.0:.3f} was asked for")

    # NEGATIVE CONTROL. A bore whose flat is cut at the rod's own chord plane, with the
    # clearance put only on the radius, is the mistake this signature exists to prevent: the
    # two flats are then coincident and the parts have to be forced together. It is not a
    # hypothetical, it is the shorter line anybody writes first.
    tight = block - (Pos(0, 0, PLATE_T / 2) * (
        Cylinder(radius=(D + CLR) / 2, height=PLATE_T * 3)
        - Pos(D / 2 - FLAT + D, 0, 0) * Box(2 * D, D * 4, PLATE_T * 9)))
    f_tight = flat_at(tight, z=PLATE_T / 2)
    want(f_tight is not None and abs(f_tight - f_rod) < 0.005,
         "putting the clearance on the radius alone leaves the two flats exactly coincident",
         f"that bore's flat measures {f_tight:.3f} against the rod's {f_rod:.3f}: "
         f"{f_tight - f_rod:+.3f} mm of air where the key has to slide")

    print()
    print("--- printed pin " + "-" * 60)
    pin, pf = retaining_pin(1.85, 19.0, 0.12, head_d=3.2, head_len=1.2, bore_d=1.95)
    lying_pin = Rot(Y=90) * pin
    lying_pin = Pos(0, 0, -lying_pin.bounding_box().min.Z) * lying_pin
    ok_pin, rpin = PR.check_part("07-pin", lying_pin, verbose=False)
    flat_pin, area_pin = lies_flat(lying_pin, min_contact=2.0)
    want(ok_pin and flat_pin,
         "the printed pin lies down, prints support-free, and replaces a filament offcut",
         f"{pf['volume']:.1f} mm3, head {pf['head_d']:.1f} x {pf['head_len']:.1f}, "
         f"bed {area_pin:.1f} mm2, islands {rpin['island_area']:.2f} mm2")

    print()
    print("--- snap joint " + "-" * 61)

    from build123d import Cylinder as _Cyl, Pos as _Pos

    # A joint inside the strain limit. A snap finger is a cantilever loaded where the BEAD touches,
    # not at its tip.
    SNAP_D, SNAP_L, SNAP_W, SNAP_B, SNAP_GZ, SNAP_C = 4.4, 11.5, 0.85, 0.55, 10.3, 0.10
    sp, sf = snap_spigot(SNAP_D, SNAP_L, wall=SNAP_W, bead=SNAP_B, slots=2, slot_w=0.7,
                         groove_z=SNAP_GZ, lead=1.4 * SNAP_B, root=0.8)
    want(len(sp.solids()) == 1,
         "the spigot is ONE solid, so the fingers are rooted rather than loose",
         f"{len(sp.solids())} solid, {PR.precise_volume(sp):.2f} mm3, "
         f"free {sf['free']:.2f} of {sf['length']:.2f}")

    want(sf["strain"] <= SNAP_STRAIN_LIMIT,
         "the finger's strain is inside what PLA comes back from",
         f"{100 * sf['strain']:.2f} % against a {100 * SNAP_STRAIN_LIMIT:.0f} % limit, "
         f"computed on the FREE length {sf['free']:.2f}, not the full {sf['length']:.2f}")

    cut, cf = snap_socket(SNAP_D, SNAP_L, bead=SNAP_B, clr=SNAP_C, groove_z=SNAP_GZ)
    host = _Pos(0, 0, SNAP_L) * _Cyl(radius=SNAP_D, height=SNAP_L * 2 + 2.0)
    sock = host - cut
    seated = sp & sock
    iv = PR.precise_volume(seated) if seated.solids() else 0.0
    want(iv < 1e-6,
         "spigot and socket sit together with no interference at the seated position",
         f"{iv:.6f} mm3")

    # THE ONE THAT MATTERS. A snap whose bead does not reach its groove assembles perfectly,
    # measures perfectly, and does not hold. So measure the CATCH itself: the volume the bead
    # shares with the groove when seated. Nothing else here can see that failure.
    r_o = SNAP_D / 2.0
    r_s = (SNAP_D + SNAP_C) / 2.0
    _bh = 2 * SNAP_B
    bead_ring = (_Pos(0, 0, SNAP_GZ) * _Cyl(radius=r_o + SNAP_B, height=_bh)
                 - _Pos(0, 0, SNAP_GZ) * _Cyl(radius=r_o, height=_bh * 3))
    groove = (_Pos(0, 0, SNAP_GZ) * _Cyl(radius=r_s + SNAP_B, height=_bh)
              - _Pos(0, 0, SNAP_GZ) * _Cyl(radius=r_s, height=_bh * 3))
    catch = bead_ring & groove
    cv = PR.precise_volume(catch) if catch.solids() else 0.0
    want(cv > 0.5, "the bead genuinely reaches into its groove, so the joint HOLDS",
         f"{cv:.4f} mm3 of catch")

    # Negative control. The check has to be able to fail or it is decoration.
    refused = False
    try:
        snap_spigot(8.0, 4.0, wall=1.2, bead=0.60, root=0.8)
    except FitError:
        refused = True
    want(refused, "an over-strained snap is REFUSED (the check can fail)",
         f"a 0.60 bead on a 1.2 wall with a 1.60 free finger strains "
         f"{100 * snap_strain(1.2, 0.60, 1.60):.1f} %")

    # And a snap whose bead sits down on the solid collar cannot flex at all.
    refused2 = False
    try:
        snap_spigot(8.0, 6.0, wall=1.2, bead=0.30, groove_z=0.5, root=0.8)
    except FitError:
        refused2 = True
    want(refused2, "a bead below the collar is REFUSED (the check can fail)",
         "groove_z 0.5 under a 0.8 root")

    print()
    print("--- face key " + "-" * 63)

    def _vol(x):
        # A CUT THAT REMOVES EVERYTHING hands back None, not an empty solid, and reaching
        # straight for `.volume` on it raises in the middle of the one check that is meant to
        # read zero. That is a crash where the answer was "clean", which reads as the check
        # never having run.
        if x is None:
            return 0.0
        if hasattr(x, "volume"):
            return x.volume
        return sum(s.volume for s in x)

    # At real numbers.
    lugs, lf = face_key(3, 3.5, 5.0, 1.6, 40.0, z=0.0, up=True, lead=0.4)
    notch, nf = face_key(3, 3.5, 5.0, 2.0, 40.0, z=0.0, up=True, clr=0.15)
    want(len(lugs.solids()) == 3, "three lugs, counted on the solid",
         f"{len(lugs.solids())} solids, {lf['volume']:.2f} mm3")
    want(lf["flank_gap"] == (0.0, 0.0), "a lug is drawn at nominal", f"{lf['flank_gap']}")
    want(0.15 <= nf["flank_gap"][0] < 0.16 and nf["flank_gap"][1] > nf["flank_gap"][0],
         "the notch's flank gap is never under the fit, and opens with radius",
         f"{nf['flank_gap'][0]:.3f} at r0, {nf['flank_gap'][1]:.3f} at r1")

    # SEATED: the lugs go in. Anything left over is metal through metal.
    seated = _vol(lugs - notch)
    want(seated < 0.01, "the lugs seat in their own notches with nothing left over",
         f"{seated:.4f} mm3 of lug outside the notch")

    # NEGATIVE CONTROL, and it is the whole point of a key: turn it and it must NOT go in.
    # Half a lug pitch is 60 degrees, which lands a lug squarely on the land between notches.
    fouled = _vol(Rot(Z=60.0) * lugs - notch)
    want(fouled > 5.0, "turned half a pitch the key JAMS (the check can fail)",
         f"{fouled:.2f} mm3 of lug in solid material")
    # And one degree off, which is the case that matters on a printed part: it still has to go.
    nudged = _vol(Rot(Z=1.0) * lugs - notch)
    want(nudged < 0.01, "one degree of misalignment still seats", f"{nudged:.4f} mm3")

    refused3 = False
    try:
        face_key(3, 3.5, 5.0, 1.6, 130.0)
    except FitError:
        refused3 = True
    want(refused3, "lugs wider than their pitch are REFUSED (the check can fail)",
         "3 x 130 deg on a 120 deg pitch")

    print()
    if fails:
        print(f"FITTINGS SELF-CHECK FAILED · {len(fails)}:")
        for x in fails:
            print(f"    - {x}")
        return 1
    # COUNT THE FINGERS ON THE SOLID. Not the loop, not the parameter: the solid. Slice above the root, where the fingers are separate, and
    # count the pieces.
    for _n in (2, 3):
        _spg, _ = snap_spigot(8.0, 12.0, wall=0.8, bead=1.0, slots=_n, slot_w=1.4,
                              groove_z=7.2, lead=1.0, root=1.0)
        _sl = _spg & (Pos(0, 0, 9.0) * Cylinder(radius=20, height=0.4))
        _got = len(_sl.solids())
        assert _got == _n, (
            f"snap_spigot(slots={_n}) built {_got} fingers. `slots` means FINGERS. A slot cut "
            f"as a full width box is already two slots.")
    print(f"  fingers: slots=2 gives 2, slots=3 gives 3, counted on the solid")

    print("FITTINGS SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_self_check())
