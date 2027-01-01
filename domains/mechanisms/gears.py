"""GEARS BEYOND THE SPUR · crown/face, helical, and pin drums.

`involute.py` makes involute spur gears. This module makes the gears that a spur gear is not.

THE IMPORTANT IDEA IN HERE IS `hob_cut`.
----------------------------------------
A face gear's tooth flank is not a shape you can write down. It is whatever surface the mating
pinion sweeps out, and it changes along the face width. Every hand-rolled "crown gear" script
fakes it with a straight-sided tooth and then the mesh binds.

So do not derive it. Cut it, the way a real gear is cut: take the actual mating pinion as a
cutter, step it through the rolling motion, and boolean-subtract every pose from the blank.
The envelope of those cuts IS the conjugate flank, exactly, to whatever angular resolution you
paid for. The same three lines generate a worm wheel, a bevel, or a non-circular gear: only the
pose list changes.

Cost is the only catch. Each pose is a boolean, so cut ONE tooth space and circular-pattern the
result rather than cutting all z of them.

CONVENTIONS (shared with involute.py)
    Gear axis is +Z, gear sits on z = 0, tooth 1 is centred on +X.
    Angles in radians internally, degrees only at the build123d boundary.
"""

import math

from build123d import Axis, Compound, Cylinder, Pos, Rot, Sphere, loft

from .involute import gear_blank, spur_gear, GearError

__all__ = [
    "hob_cut", "rolling_poses", "crown_gear", "helical_gear", "herringbone_gear", "pin_drum",
    "crown_pitch_radius", "GearError",
]


# ===========================================================================================
# Generate by subtraction
# ===========================================================================================

def hob_cut(blank, cutter, poses, *, progress=None):
    """Subtract `cutter` from `blank` once per pose. The envelope is the conjugate form.

    poses: iterable of build123d Location. Each is applied to the cutter before subtracting.
    """
    out = blank
    n = len(poses)
    for i, loc in enumerate(poses):
        out -= loc * cutter
        if progress and (i % max(1, n // 10) == 0 or i == n - 1):
            progress(i + 1, n)
    return out


def tip_interference_limit(z_gear, z_pinion, m, alpha_deg, *, x_gear=0.0, x_pinion=0.0):
    """Largest tip radius the BIG gear may have before it gouges the pinion. In mm.

    Involute teeth are only conjugate along the line of action. Past the point where that line
    touches the pinion's base circle there is no involute left to mesh with, so a tooth tip that
    reaches beyond it digs into the pinion's flank and the pair simply will not turn:

        r_a_max = sqrt( r_b_gear^2 + (a * sin(alpha))^2 )

    with a the centre distance. This is why 17 teeth is the usual minimum against a rack, and it
    bites hardest when the ratio is extreme.

    An example. A 94 tooth wheel driving a 9 tooth pinion at full 1.0 module addendum wanted a
    60.00 mm tip and the limit is 59.42, so the two solids overlapped by 26.34 mm3 AT EVERY
    ANGLE. It read like a phasing error and no phase existed: an entire tooth pitch was scanned
    and the interference never moved off 26.33. Nothing about the inputs said anything was
    wrong, exactly like the half-cut crown gear.

    The cure is a balanced profile shift, positive on the pinion and negative on the wheel,
    which is what `x_gear` and `x_pinion` are for.
    """
    a = m * (z_gear + z_pinion) / 2.0 + m * (x_gear + x_pinion)
    r_b = (m * z_gear / 2.0) * math.cos(math.radians(alpha_deg))
    return math.sqrt(r_b ** 2 + (a * math.sin(math.radians(alpha_deg))) ** 2)


def check_mesh(z_gear, z_pinion, m, alpha_deg, *, ra_gear, ra_pinion,
               x_gear=0.0, x_pinion=0.0):
    """Raise if this pair cannot mesh. Returns the facts when it can.

    Checks BOTH directions: the wheel's tip against the pinion's base circle, which is the one
    that bites on a high ratio, and the pinion's tip against the wheel's, which almost never
    does but costs nothing to state.
    """
    lim_g = tip_interference_limit(z_gear, z_pinion, m, alpha_deg,
                                   x_gear=x_gear, x_pinion=x_pinion)
    lim_p = tip_interference_limit(z_pinion, z_gear, m, alpha_deg,
                                   x_gear=x_pinion, x_pinion=x_gear)
    if ra_gear > lim_g + 1e-9:
        raise GearError(
            f"{z_gear}t tip radius {ra_gear:.3f} exceeds the interference limit {lim_g:.3f} "
            f"against a {z_pinion}t pinion. Its tips will gouge the pinion's flank and the pair "
            f"will not turn at ANY phase. Shorten the addendum or use a balanced profile shift.")
    if ra_pinion > lim_p + 1e-9:
        raise GearError(
            f"{z_pinion}t tip radius {ra_pinion:.3f} exceeds the interference limit {lim_p:.3f} "
            f"against a {z_gear}t wheel.")
    return {
        "limit_gear": lim_g, "limit_pinion": lim_p,
        "headroom_gear": lim_g - ra_gear, "headroom_pinion": lim_p - ra_pinion,
        "centre_distance": m * (z_gear + z_pinion) / 2.0 + m * (x_gear + x_pinion),
    }


def crown_pitch_radius(z_crown, z_pinion, m):
    """Radius on the crown's face where the pinion's pitch cylinder touches.

    A 90 degree face-gear drive with intersecting axes rolls without slip when the crown's
    contact radius carries the same surface speed as the pinion's pitch cylinder, so
    r_crown / r_pinion = z_crown / z_pinion.
    """
    r_pinion = m * z_pinion / 2.0
    return r_pinion * z_crown / z_pinion


def rolling_poses(z_crown, z_pinion, m, *, steps=25, sweep_pitches=1.6, pinion_len=0.0):
    """Poses of a spur pinion rolling on a crown gear, expressed in the CROWN's frame.

    The pinion axis is radial: it points along +X and passes through the crown axis, sitting at
    height z = 0 (the crown's face plane is cut down from above). Holding the crown still and
    walking the pinion backwards around it is the same relative motion as the real drive.

    sweep_pitches: how far either side of centre to roll, in crown tooth pitches. Needs to be
    over 1.0 or the cut does not close on the neighbouring tooth and you get a witness ridge.
    """
    r_c = crown_pitch_radius(z_crown, z_pinion, m)
    ratio = z_crown / z_pinion
    half = sweep_pitches * math.pi / z_crown          # half sweep, in crown radians
    poses = []
    for i in range(steps):
        t = -half + 2 * half * i / (steps - 1) if steps > 1 else 0.0
        theta_c = t                      # crown angle
        theta_p = t * ratio              # pinion angle, opposite sense in its own frame
        # cutter is authored on +Z axis at origin; stand it on the radial (+X) axis first
        loc = (Rot(Z=math.degrees(-theta_c))
               * Pos(r_c, 0, 0)
               * Rot(Y=90)
               * Pos(0, 0, -pinion_len / 2.0)
               * Rot(Z=math.degrees(theta_p)))
        poses.append(loc)
    return poses


# ===========================================================================================
# Crown / face gear
# ===========================================================================================

def _count_crown_teeth(solid, r_c, total_h, *, ring_t=0.05, probe_h=0.30):
    """Count teeth by intersecting a hair-thin annulus at the pitch radius, just under the tip.

    Same trick involute.gear_facts uses on a spur gear: at that height the teeth are separate
    islands, so the intersection falls into exactly one lump per tooth. It reads the SOLID, so
    it cannot agree with the inputs the way a parameter comparison can.
    """
    z_lo = total_h - probe_h - 0.05          # a sliver of height just below the tooth tips
    outer = Cylinder(radius=r_c + ring_t / 2, height=probe_h)
    inner = Cylinder(radius=r_c - ring_t / 2, height=probe_h * 3)
    ring = Pos(0, 0, z_lo + probe_h / 2) * (outer - inner)
    probe = solid & ring
    if not hasattr(probe, "solids"):
        return 0
    return len(probe.solids())

def crown_gear(z_crown, z_pinion, m, alpha_deg, *, rim_id, rim_od, face_h, web_h,
               backlash=0.12, steps=9, pinion_len=None, root_clear=0.35, batch=4,
               sliver_frac=1e-4, progress=None):
    """A crown gear: axial teeth standing on an annular face, cut by the real mating pinion.

    rim_id / rim_od bracket the toothed band. face_h is how proud the teeth stand above the web,
    web_h is the solid disc under them. Returns (solid, facts_dict).

    backlash is applied by fattening the CUTTER, which is how backlash is really made: a thicker
    tool removes more material and both flanks move back by half of it.
    """
    r_c = crown_pitch_radius(z_crown, z_pinion, m)
    if not (rim_id < r_c < rim_od):
        raise GearError(
            f"crown pitch radius {r_c:.3f} is outside the toothed band "
            f"{rim_id:.3f}..{rim_od:.3f}; the mesh would fall off the rim")

    r_p = m * z_pinion / 2.0
    if pinion_len is None:
        pinion_len = (rim_od - rim_id) + 2.0

    # The cutter: the mating pinion, fattened by the backlash, and grown at the tip by the
    # root clearance so it digs a proper root under the crown tooth.
    da = 2 * (r_p + m + root_clear)
    df = 2 * (r_p - 1.25 * m)
    cutter, _fl = spur_gear(
        z_pinion, m, math.radians(alpha_deg), 0.0,
        width=pinion_len, ra=da / 2, rf=df / 2,
        thinning=-backlash,            # negative thinning = fatter tooth = backlash in the mate
        root_fillet=0.3,
    )

    # Blank: web disc plus the annular tooth band standing on it.
    total_h = web_h + face_h
    web = Cylinder(radius=rim_od, height=web_h)
    web = Pos(0, 0, web_h / 2) * web
    band = Cylinder(radius=rim_od, height=face_h) - Cylinder(radius=rim_id, height=face_h * 3)
    band = Pos(0, 0, web_h + face_h / 2) * band
    blank = web + band

    # Cut one tooth space, then pattern it. The pose list is authored with the face plane at
    # z = 0, so lift the whole cut operation to the top of the band.
    poses = rolling_poses(z_crown, z_pinion, m, steps=steps,
                          pinion_len=pinion_len)
    # The pinion rides ABOVE the crown's face. Its pitch cylinder is tangent to the crown's
    # pitch PLANE, which sits one addendum below the tooth tip, so the axis goes at
    # z_pitch + r_p. Putting it below instead is the classic way to cut a face gear inside out.
    z_pitch = total_h - m
    lift = Pos(0, 0, z_pitch + r_p)
    poses = [lift * p for p in poses]

    one = hob_cut(blank, cutter, poses, progress=progress)

    # The material one tooth space removed. A subtraction can come back as a loose list of
    # lumps rather than a single shape, and a Location will not multiply a list, so coerce.
    gap = blank - one
    if not hasattr(gap, "rotate"):
        gap = Compound(list(gap))

    # Pattern the gap. Batch size matters enormously and neither extreme is right:
    #   batch = 1   ... z_crown sequential cuts against a shape whose face count climbs every
    #                   time. Ran past 10 minutes on a 50t crown.
    #   batch = z   ... one cut with a z-piece compound tool. Measured on a 36t crown:
    #                   449 s and a 10 GB peak, which OOM-kills on this box.
    # Middle is cheap. A handful of medium tools keeps every intermediate small.
    tools = [gap] + [gap.rotate(Axis.Z, 360.0 * k / z_crown) for k in range(1, z_crown)]
    solid = blank
    for i in range(0, len(tools), batch):
        chunk = tools[i:i + batch]
        solid -= Compound(chunk) if len(chunk) > 1 else chunk[0]
        if progress:
            progress(min(i + batch, len(tools)), len(tools))

    # A chain of subtractions can hand back a ShapeList rather than a Shape. That has no
    # .wrapped, so it cannot be exported or measured. Collapse it to one shape here rather than
    # making every caller deal with it.
    if not hasattr(solid, "wrapped"):
        lumps = list(solid)
        if not lumps:
            raise GearError("crown gear cut away to nothing; check the cutter lift")
        solid = lumps[0] if len(lumps) == 1 else Compound(lumps)

    # Cull slivers. A boolean at a tooth tip routinely leaves specks of a few microns across
    # with zero measurable volume. They are not geometry, they are numerical debris, and they
    # make the part read as six solids instead of one.
    sols = solid.solids()
    if len(sols) > 1:
        biggest = max(s.volume for s in sols)
        keep = [s for s in sols if s.volume > sliver_frac * biggest]
        dropped = len(sols) - len(keep)
        solid = keep[0] if len(keep) == 1 else Compound(keep)
    else:
        dropped = 0

    # MEASURE THE TEETH ON THE FINISHED SOLID. This is not belt and braces, it is the whole
    # point: OCC will quietly return a half-cut gear and report no error. Observed on this very
    # part, where raising `steps` from 9 to 11 removed a THIRD of the material it should have,
    # produced five slivers, and ran three times faster because it was doing less work. Nothing
    # in the inputs said anything was wrong. Only the output did.
    teeth = _count_crown_teeth(solid, r_c, total_h)
    if teeth != z_crown:
        raise GearError(
            f"crown gear came out with {teeth} teeth, not {z_crown}. The boolean chain failed "
            f"partway. Try a different `steps` (9 is known good for 36t) or a smaller `batch`.")

    facts = {
        "pitch_radius": r_c,
        "pinion_pitch_radius": r_p,
        "teeth_measured": teeth,
        "slivers_dropped": dropped,
        "solid_count": len(solid.solids()),
        "band_id": rim_id,
        "band_od": rim_od,
        "poses_cut": len(poses),
        "total_height": total_h,
    }
    return solid, facts


# ===========================================================================================
# Helical
# ===========================================================================================

def helical_sections(width, m, beta_deg, *, per_axial_pitch=4.0):
    """How many loft slices a helical gear of this face width needs. Never guess this.

    The loft is the only approximation in a helical gear here, and a coarse one does not look
    coarse, it comes out FAT. Measured on a 94 tooth wheel, 22 mm face, beta 35:

        7 sections, 3.67 mm apart    volume 232873.6 mm3     <- 1.4 percent over
        9 sections, 2.75 mm apart    volume 229703.5
       13 sections, 1.83 mm apart    volume 229703.5         <- converged
       21 sections, 1.10 mm apart    volume 229703.5

    The tip radius is exactly right in all four, and the extra material sits on the FLANKS,
    where it eats the backlash. The 7 section wheel overlapped its mating pinion by 18.50 mm3 at
    every angle of an entire tooth pitch, and the 13 section one reads 0.0000. Nothing about the
    inputs said anything was wrong; only the volume did.

    The unit that matters is the AXIAL PITCH, p_x = pi*m/tan(beta), the axial distance over
    which the tooth turns through one whole tooth. Both gears of a mesh share it by definition,
    so one rule covers a 94 tooth wheel and a 9 tooth pinion alike. A quarter of it is
    comfortably inside where the volume converges.
    """
    p_x = math.pi * m / math.tan(math.radians(beta_deg))
    return max(3, int(math.ceil(width / (p_x / per_axial_pitch))) + 1)


def helical_gear(z, m, alpha, x, *, width, ra, rf, beta_deg, sections=None,
                 thinning=0.0, root_fillet=0.4, bore=None, hand="right"):
    """A helical gear, built by lofting the spur section through its own twist.

    beta_deg is the helix angle at the reference cylinder. The twist over the face width is
        phi = width * tan(beta) / r_ref
    which is the definition, not an approximation. The approximation is the loft, and
    `sections` defaults to whatever `helical_sections` says the face width needs. Passing a
    number overrides that, and the docstring above is what happens when the number is too small.

    A helical mesh makes AXIAL THRUST,
        F_axial = F_tangential * tan(beta)
    which most gearboxes have to carry on a bearing or cancel, as `herringbone_gear` does.
    """
    if sections is None:
        sections = helical_sections(width, m, beta_deg)
    r_ref = m * z / 2.0
    twist = width * math.tan(math.radians(beta_deg)) / r_ref     # radians over the face
    if hand == "left":
        twist = -twist

    faces = []
    for i in range(sections):
        t = i / (sections - 1)
        face, fl = gear_blank(z, m, alpha, x, ra, rf, thinning, root_fillet)
        placed = Pos(0, 0, t * width) * Rot(Z=math.degrees(t * twist)) * face
        faces.append(placed)

    solid = loft(faces, ruled=False)
    if bore:
        solid -= Pos(0, 0, width / 2) * Cylinder(radius=bore / 2, height=width * 3)

    solid.label = f"{z}t_m{m}_beta{beta_deg:g}{hand[0]}"
    facts = {
        "helix_angle_deg": beta_deg,
        "twist_deg_over_face": math.degrees(twist),
        "axial_thrust_ratio": math.tan(math.radians(beta_deg)),
        "sections": sections,
        "reference_radius": r_ref,
    }
    return solid, facts


def herringbone_gear(z, m, alpha, x, *, width, ra, rf, beta_deg, sections=None,
                     thinning=0.0, root_fillet=0.4, bore=None, apex_up_hand="right"):
    """A herringbone (double helical) gear: two helical halves of opposite hand, apex at width/2.

    It runs smoother than a spur gear without the helical's AXIAL THRUST, because the two halves
    cancel it. A mesh of two herringbones also CENTRES ITSELF
    axially, which on a planet that floats on its post is a small free gift.

    THE TOP HALF STARTS WHERE THE BOTTOM HALF ENDS. `helical_gear` twists from zero at z 0, so
    the upper half is rotated by the lower half's whole twist before it is lifted into place, or
    the apex is a step of `twist_deg_over_face` and the fuse leaves two solids. The two halves
    share a planar face at the apex; they fuse to ONE solid (checked, and `.solids()` is asserted
    to be 1, because a shared face can also come back as a ShapeList).

    The mate of a right-hand-below herringbone is a LEFT-hand-below one of the same beta. Pass
    `apex_up_hand="left"` for the planets when the sun is "right".
    """
    half = width / 2.0
    lo_hand = apex_up_hand
    hi_hand = "left" if apex_up_hand == "right" else "right"
    lo, lf = helical_gear(z, m, alpha, x, width=half, ra=ra, rf=rf, beta_deg=beta_deg,
                          sections=sections, thinning=thinning, root_fillet=root_fillet,
                          hand=lo_hand)
    hi, hf = helical_gear(z, m, alpha, x, width=half, ra=ra, rf=rf, beta_deg=beta_deg,
                          sections=sections, thinning=thinning, root_fillet=root_fillet,
                          hand=hi_hand)
    hi = Pos(0, 0, half) * Rot(Z=lf["twist_deg_over_face"]) * hi
    solid = lo + hi
    n = len(solid.solids())
    if n != 1:
        raise GearError(f"herringbone halves did not fuse into one solid ({n})")
    if bore:
        solid -= Pos(0, 0, half) * Cylinder(radius=bore / 2, height=width * 3)
    solid.label = f"{z}t_m{m}_hb{beta_deg:g}{lo_hand[0]}"
    facts = dict(lf)
    facts.update({
        "herringbone": True,
        "hand_below_apex": lo_hand,
        "axial_thrust_ratio": 0.0,          # the halves cancel it; that is the point of the V
        "apex_z": half,
        "half_twist_deg": lf["twist_deg_over_face"],
        "expected_volume": lo.volume + hi.volume,
    })
    return solid, facts


# ===========================================================================================
# Pin drum · pins that pluck a reed
# ===========================================================================================

_seam_note = """
THE SEAM TRAP · why a pin is placed with Rot, not with cos/sin into Pos
----------------------------------------------------------------------
A sphere is a surface of REVOLUTION. It has a seam meridian where its u parameter wraps from
2*pi back to 0, and two degenerate pole vertices. That seam is a property of the surface's own
local frame, not of where the shape sits.

`Pos(r*cos(a), r*sin(a), z) * Sphere(rad)` only TRANSLATES. Every pin on the drum therefore
keeps its seam pointing at global +X, no matter which way round the drum the pin actually sits.
A pin on the far side has the drum wall trimming a cap off its INBOARD side, and for a pin
somewhere near the far side that cap swallows the seam. The solid is correct in memory and its
volume is right, but writing it to STEP and reading it back mis-resolves the seamed face and
takes a bite out of the drum.

Measured on a 7.5 mm drum with 0.6 mm pins standing 1.0 mm proud:

    pin at   0..132 deg      round-trips exact
    pin at 135..225 deg      LOSES 1.8096 mm3, twice the whole pin's volume
    pin at exactly 180 deg   round-trips exact, because the seam lands on the cap's own axis
                             of symmetry and the degenerate case resolves

So the loss was a fixed multiple of the sphere volume that did not scale with pin count, which
is what made it look like a mysterious constant rather than a per-pin fault: with 8, 10 or 12
pins exactly two of them land in the band, so the total sat at 3.6191 mm3 every time.

`Rot(Z=a) * Pos(off, 0, z) * Sphere(rad)` carries the seam round with the pin, so it always
points radially outward, well clear of the trimmed cap. The geometry is identical (a sphere is
rotationally symmetric about its own centre); only the parameterisation moves. Rule of thumb:
POSITION A PRIMITIVE THE WAY IT IS ORIENTED, not by computing coordinates.
"""


def pin_drum(n_pins, *, drum_r, drum_h, pin_r, pin_proud, bore=None, phase_deg=0.0,
             rounded=True):
    """A drum carrying n_pins standing proud of its rim, for plucking a reed.

    The pitch you hear is the IMPACT RATE, n_pins * drum_rev_per_second, not a resonance. So
    the pin only has to survive being hit and let go cleanly: rounded, short, and no undercut.

    PLACE EACH PIN WITH A ROTATION, NEVER WITH A BARE TRANSLATION. See `_seam_note` below: it
    looks like a free choice and it is not. Getting it wrong silently corrupts the STEP.
    """
    drum = Cylinder(radius=drum_r, height=drum_h)
    drum = Pos(0, 0, drum_h / 2) * drum

    off = drum_r + pin_proud - pin_r
    pins = None
    for k in range(n_pins):
        deg = phase_deg + 360.0 * k / n_pins
        if rounded:
            p = Sphere(radius=pin_r)
        else:
            p = Cylinder(radius=pin_r, height=drum_h * 0.6)
        # Rot THEN Pos, so the primitive's own seam is carried round with it and always ends up
        # pointing radially OUTWARD, clear of the cap the drum wall trims away.
        p = Rot(Z=deg) * Pos(off, 0, drum_h / 2) * p
        pins = p if pins is None else pins + p

    solid = drum + pins
    if bore:
        solid -= Pos(0, 0, drum_h / 2) * Cylinder(radius=bore / 2, height=drum_h * 3)

    facts = {
        "n_pins": n_pins,
        "tip_radius": drum_r + pin_proud,
        "pin_lift": pin_proud,
    }
    return solid, facts


# ===========================================================================================
# Self-check · the negative controls have to fail, or none of it means anything
# ===========================================================================================

def _self_check():
    from build123d import Cylinder, Pos, Sphere

    from .printability import step_roundtrip_delta

    fails = []

    def expect(cond, label, detail=""):
        print(f"[{'  ok  ' if cond else ' FAIL '}] {label:<44} {detail}")
        if not cond:
            fails.append(label)

    print("GEARS self-check")
    print()

    # --- helical: the twist is the definition, so it must come back exactly -----------------
    _h, hf = helical_gear(20, 1.5, math.radians(20), 0.0, width=8.0,
                          ra=16.0, rf=13.1, beta_deg=25.0)
    want_twist = math.degrees(8.0 * math.tan(math.radians(25.0)) / 15.0)
    expect(abs(hf["twist_deg_over_face"] - want_twist) < 1e-9,
           "helical twist over the face",
           f"{hf['twist_deg_over_face']:.4f} deg vs {want_twist:.4f} closed form")
    expect(abs(hf["axial_thrust_ratio"] - math.tan(math.radians(25.0))) < 1e-12,
           "helical axial thrust ratio", f"{hf['axial_thrust_ratio']:.4f}")

    # --- the loft has to be fine enough, and "fine enough" is measurable ---------------------
    # NEGATIVE CONTROL: a coarse loft comes out FAT, not coarse-looking. The volume is the tell
    # and it is the only tell: the tip radius is exactly right either way. If this ever stops
    # showing a difference the default has gone blind.
    g_args = dict(width=20.0, ra=16.0, rf=13.1, beta_deg=35.0, root_fillet=0.3)
    coarse, _ = helical_gear(30, 1.0, math.radians(20), 0.0, sections=4, **g_args)
    fine, _ = helical_gear(30, 1.0, math.radians(20), 0.0, sections=33, **g_args)
    auto_n = helical_sections(20.0, 1.0, 35.0)
    auto, _ = helical_gear(30, 1.0, math.radians(20), 0.0, **g_args)
    fat = 100.0 * (coarse.volume - fine.volume) / fine.volume
    expect(fat > 0.2, "a COARSE loft is measurably FAT (the fault, still visible)",
           f"4 sections is {fat:+.2f} % over a 33 section reference")
    expect(abs(auto.volume - fine.volume) / fine.volume < 5e-4,
           "the default section count has converged",
           f"{auto_n} sections, within {100*abs(auto.volume-fine.volume)/fine.volume:.4f} % of it")

    # --- crown pitch radius rolls without slip ----------------------------------------------
    r_c = crown_pitch_radius(36, 12, 1.5)
    expect(abs(r_c - 27.0) < 1e-12, "crown pitch radius", f"{r_c:.4f} mm for 36t/12t at m1.5")
    # NEGATIVE CONTROL: a pitch radius off the toothed band has to raise, not quietly mesh
    # in mid air.
    try:
        crown_gear(36, 12, 1.5, 20.0, rim_id=30.0, rim_od=34.0, face_h=3.0, web_h=3.0)
        expect(False, "crown gear off the rim REJECTED", "it accepted an impossible band")
    except GearError as e:
        expect("outside the toothed band" in str(e),
               "crown gear off the rim REJECTED", str(e)[:52])

    # --- tip interference -------------------------------------------------------------------
    # NEGATIVE CONTROL FIRST: a real pair at full addendum that MUST be rejected. Built, it reads
    # 26.34 mm3 of metal through metal at every angle of an entire tooth pitch.
    try:
        check_mesh(94, 9, 1.25, 20.0, ra_gear=60.0, ra_pinion=6.875)
        expect(False, "94t on 9t at full addendum is REJECTED", "it accepted a pair that jams")
    except GearError as e:
        expect("gouge" in str(e), "94t on 9t at full addendum is REJECTED",
               f"limit {tip_interference_limit(94, 9, 1.25, 20.0):.2f} mm against a 60.00 tip")
    # And the balanced profile shift that fixes it must be accepted.
    ok_facts = check_mesh(94, 9, 1.25, 20.0, ra_gear=59.375, ra_pinion=7.5,
                          x_gear=-0.5, x_pinion=0.5)
    expect(ok_facts["headroom_gear"] > 0, "a balanced profile shift makes the same pair mesh",
           f"{ok_facts['headroom_gear']:.3f} mm of headroom at the wheel's tip")
    # An ordinary pair passes, but only just, and that is the real lesson rather than a
    # comfortable margin: a standard 2:1 at full addendum clears the limit by 0.62 mm. Textbook
    # gearing lives right up against this line, which is exactly why 17 teeth is the classic
    # minimum and why an extreme ratio falls off it so fast.
    mild = check_mesh(40, 20, 1.5, 20.0, ra_gear=31.5, ra_pinion=16.5)
    expect(0.0 < mild["headroom_gear"] < 2.0, "an ordinary 2:1 pair passes, but only just",
           f"{mild['headroom_gear']:.2f} mm of headroom at full addendum")
    # And the classic boundary, against something close to a rack: 17 teeth is fine, 11 is not.
    ok17 = check_mesh(200, 17, 1.0, 20.0, ra_gear=101.0, ra_pinion=9.5)
    expect(ok17["headroom_gear"] > 0, "17 teeth against a near-rack is fine",
           f"{ok17['headroom_gear']:.2f} mm")
    try:
        check_mesh(200, 11, 1.0, 20.0, ra_gear=101.0, ra_pinion=6.5)
        expect(False, "11 teeth against a near-rack is REJECTED", "it accepted an undercut pair")
    except GearError:
        expect(True, "11 teeth against a near-rack is REJECTED",
               f"limit {tip_interference_limit(200, 11, 1.0, 20.0):.2f} vs a 101.00 tip")

    # --- the seam trap ----------------------------------------------------------------------
    # This is the whole reason pin_drum places with Rot.
    drum, df = pin_drum(12, drum_r=7.5, drum_h=2.6, pin_r=0.6, pin_proud=1.0)
    d_ok = step_roundtrip_delta(drum, "drum-rot")
    expect(abs(d_ok) < 1e-6, "pin drum survives a STEP round-trip",
           f"delta {d_ok:.4f} mm3 on {drum.volume:.2f} mm3")
    expect(df["n_pins"] == 12 and abs(df["tip_radius"] - 8.5) < 1e-12,
           "pin drum facts", f"tip radius {df['tip_radius']:.2f} mm")

    # NEGATIVE CONTROL: the old translate-only placement, which MUST still lose volume. If this
    # ever starts passing, OCC has been fixed and the comment above can be retired. Until then a
    # green here would mean the check has gone blind.
    bad = Pos(0, 0, 1.3) * Cylinder(radius=7.5, height=2.6)
    for k in range(12):
        a = math.radians(360.0 * k / 12)
        bad += Pos(7.9 * math.cos(a), 7.9 * math.sin(a), 1.3) * Sphere(radius=0.6)
    d_bad = step_roundtrip_delta(bad, "drum-translate")
    expect(abs(d_bad) > 1e-3, "translate-only pins STILL corrupt the STEP",
           f"delta {d_bad:.4f} mm3, the fault the Rot placement fixes")

    print()
    if fails:
        print(f"GEARS SELF-CHECK FAILED · {len(fails)}:")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("GEARS SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_self_check())
