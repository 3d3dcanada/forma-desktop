"""PATTERNS · cutters that turn a plain plate into a designed one.

Holes in a pattern make a plate lighter and better looking, and they print well. Every generator
returns a CUTTER SOLID to subtract, never a finished plate, so a plate can take a pattern without
the pattern knowing anything about the plate.

THE THREE WAYS A PATTERN BREAKS A PART
--------------------------------------
0. IT EATS THE PLATE'S EDGE. Clipping cells against ONE CIRCLE CENTRED ON THE ORIGIN works on a
   round plate only. On a hub with arms, or two lobes joined by a waist, a cell can sit inside
   the circle and still straddle the real edge of an arm, and it bites a chunk out of it.

   The cure is `outline=`. A generator is handed the plate's OWN cross-section, eroded by the
   clearance, and a cell survives only if it falls ENTIRELY inside it. The outline is SECTIONED
   OFF THE REAL SOLID rather than described, so it cannot drift from the plate being cut, and
   `edge_intact` then measures the finished silhouette to prove the edge was never touched.

1. IT SEVERS THE PLATE. Five wide boxes at 72 degree spacing overlap, and the web
   comes apart into loose pieces. A pattern that severs
   its plate is the DEFAULT failure here, not an edge case, so `check_pattern` counts solids
   before it looks at anything else.

2. IT LANDS TANGENT TO SOMETHING. A cell whose edge grazes a
   bore, a rim or a slot comes back tangent, and a tangent boolean makes a solid that measures
   perfectly and exports a non-manifold STL that no slicer will take. A grip scallop
   whose radius is exactly the grip's radius minus the rim's does it.

   The cure here is structural rather than careful: every generator takes a KEEP-OUT list, and
   a cell that comes within `clearance` of a keep-out is DROPPED WHOLE. It is never trimmed. A
   trimmed cell is how you get a sliver and a sliver on a rim is how you get a tangency.

DETERMINISM IS NOT OPTIONAL. `voronoi` takes its seed points as an argument and `poisson_points`
takes an integer seed and runs its own generator, so the same call gives the same part forever.
A part that changes between the check and the file means the check was about another part.

    ./.venv/bin/python -u -m domains.mechanisms.patterns
"""

import math

from build123d import (
    Box, Circle, Cylinder, Kind, Mode, Polyline, Pos, RegularPolygon, Rot, Sketch, Spline,
    extrude, make_face, offset,
)

__all__ = [
    "PatternError", "hex_lattice", "web", "voronoi", "swept_slots", "wall_slots",
    "poisson_points", "measure_min_wall", "check_pattern", "rounded",
    "outline_at", "erode", "edge_intact",
]


class PatternError(RuntimeError):
    pass


# ===========================================================================================
# Small shared geometry
# ===========================================================================================

def rounded(sketch, radius):
    """Round a 2D sketch's convex corners by eroding and dilating it.

    Cheaper and far more robust than filleting a vertex list, because it does not care how many
    corners there are or which ones exist. A sharp inside corner in a printed plate is a stress
    riser and reads as unfinished; every window in here gets this treatment.
    """
    if radius <= 0:
        return sketch
    small = offset(sketch, -radius, kind=Kind.ARC, mode=Mode.PRIVATE)
    if small is None or not small.faces():
        raise PatternError(
            f"corner radius {radius:.3f} is too big for this cell: eroding by it left nothing")
    return offset(small, +radius, kind=Kind.ARC, mode=Mode.PRIVATE)


# ===========================================================================================
# THE PLATE'S REAL BOUNDARY · sectioned off the solid, never described
# ===========================================================================================

def outline_at(solid, z=None, *, thin=0.02):
    """The solid's plan view at height z, as a 2D sketch lying on z = 0.

    SECTIONED, NOT STATED. A pattern clipped against an outline somebody typed out is a pattern
    clipped against what the plate was MEANT to be, and this project's first law is that you
    measure the part. Cutting the real solid means the clip cannot drift from the plate, and it
    picks up anything else standing there at that height, a post foot or a boss, for free.
    """
    bb = solid.bounding_box()
    if z is None:
        z = (bb.min.Z + bb.max.Z) / 2.0
    span = max(bb.size.X, bb.size.Y) * 2.0 + 20.0
    slab = solid & (Pos(bb.center().X, bb.center().Y, z) * Box(span, span, thin))
    if slab is None or not slab.faces():
        raise PatternError(f"there is no material at z = {z:.3f} to take an outline from")
    z_lo = slab.bounding_box().min.Z
    faces = [f for f in slab.faces()
             if f.bounding_box().size.Z < 1e-6 and abs(f.bounding_box().min.Z - z_lo) < 1e-6]
    if not faces:
        raise PatternError(f"no flat section came back at z = {z:.3f}")

    # FACING UP, ALWAYS. These faces came off the UNDERSIDE of the section slab, so their
    # normals point at the floor, and a sketch's normal is not decoration: `extrude` follows
    # it. Handing one of these straight to `extrude(sketch, amount=h)` builds the solid
    # DOWNWARD from the plane it was asked to sit on, and if anything else is then added at
    # the top the part comes back as two disconnected slabs with the full height of air
    # between them. It measures a plausible volume and its bounding box is the right size.
    # A plan view faces up. It is normalised here, once, rather than in every caller.
    out = []
    for f in faces:
        f = Pos(0, 0, -z_lo) * f
        if f.normal_at().Z < 0:
            f = -f
        out.append(f)
    return Sketch(out)


def erode(outline, by):
    """The outline pulled in by `by` on every side. This is the region a cell has to fit inside.

    Kind.ARC on the way in, because at a re-entrant corner an arc bulges INTO the region being
    kept, which makes the answer conservative. A clip that errs is allowed to err toward
    dropping a cell; erring the other way is the defect this whole change exists to remove.
    """
    if by <= 0:
        return outline
    try:
        small = offset(outline, -by, kind=Kind.ARC, mode=Mode.PRIVATE)
    except Exception as ex:
        raise PatternError(
            f"eroding this outline by {by:.3f} mm failed ({ex}); the plate has a feature "
            f"narrower than twice the clearance") from ex
    if small is None or not small.faces():
        raise PatternError(
            f"eroding this outline by {by:.3f} mm left nothing at all; the clearance is "
            f"wider than the plate")
    return small


def _area_of(sk):
    try:
        return sum(f.area for f in sk.faces())
    except Exception:
        return 0.0


def _fits_inside(cell, keep, *, tol=1e-4):
    """Is this cell ENTIRELY inside the keep region? Asked as a boolean, so it is exact.

    Never asked by sampling the cell's edge. A notch in the plate narrower than the sample
    spacing passes straight through a sampled test, and a notch is exactly what the gap between
    two arms is. The subtraction cannot miss one.
    """
    try:
        left = cell - keep
    except Exception:
        return False
    if left is None:
        return True
    return _area_of(left) <= tol * max(1.0, _area_of(cell))


def _tiling(outline, r_out, centre):
    """Where to lay the cell field down, and how far it has to reach.

    `centre` stays the caller's, always. It is the lattice's ORIGIN and therefore its phase,
    which is a design decision: centred between two lobes, a honeycomb
    reads as one field across the whole plate rather than two fields that meet in the middle.

    Only the REACH comes from the outline, measured from that origin to the furthest corner of
    the plate, so the field always covers the whole thing however far off-centre the origin is.
    """
    if outline is None:
        return centre, r_out
    bb = outline.bounding_box()
    reach = 1.0 + max(math.hypot(cx - centre[0], cy - centre[1])
                      for cx in (bb.min.X, bb.max.X) for cy in (bb.min.Y, bb.max.Y))
    return centre, reach


def _clear_of(x, y, reach, keepouts, clearance, r_in, r_out, centre=(0.0, 0.0)):
    """Is a cell at (x, y) reaching `reach` from its own centre clear of everything?

    Returns (ok, why). The rule is deliberately blunt: clear by a real margin or be dropped.
    """
    d = math.hypot(x - centre[0], y - centre[1])
    if d + reach > r_out - clearance:
        return False, f"crosses the r{r_out:.2f} rim"
    if r_in > 0.0 and d - reach < r_in + clearance:
        return False, f"crosses the r{r_in:.2f} bore"
    for kx, ky, kr in keepouts:
        gap = math.hypot(x - kx, y - ky) - reach - kr
        if gap < clearance:
            return False, f"within {gap:.3f} of the keep-out at ({kx:.1f}, {ky:.1f})"
    return True, ""


def _face_clear(face, keepouts, clearance, r_in, r_out, samples=12):
    """The same question as `_clear_of`, asked of a cell's ACTUAL boundary.

    `_clear_of` bounds a cell by its circumscribed circle, which can never accept a cell that
    should be dropped, so it is safe. What it cannot do is judge a big non-round window: a
    5 spoke web window centred at r 18 has corners 13 mm from its own centroid, so the circle
    test read it as reaching r 31 on a 30 mm plate and threw the entire pattern away. Sampling
    the real edges costs more and is exact, which is the right trade for a handful of windows.
    """
    for e in face.edges():
        for k in range(samples + 1):
            p = e.position_at(k / samples)
            d = math.hypot(p.X, p.Y)
            if d > r_out - clearance:
                return False, f"edge reaches r{d:.2f} on an r{r_out:.2f} plate"
            if r_in > 0.0 and d < r_in + clearance:
                return False, f"edge reaches in to r{d:.2f} over an r{r_in:.2f} bore"
            for kx, ky, kr in keepouts:
                gap = math.hypot(p.X - kx, p.Y - ky) - kr
                if gap < clearance:
                    return False, f"edge passes {gap:.3f} from the keep-out at ({kx:.1f}, {ky:.1f})"
    return True, ""


def _union(solids):
    if not solids:
        return None
    out = solids[0]
    for s in solids[1:]:
        out = out + s
    return out


def _sketch_union(cells):
    """Fuse 2D cells and hand back something `extrude` will always accept.

    Adding two DISJOINT sketches gives a Sketch, but adding two that OVERLAP gives a bare Face,
    and adding a Sketch to that Face gives a list, which `extrude` then tries to read as a
    plane and dies on. Nothing about the pattern is wrong when that happens, only the type, so
    normalise it here rather than making every caller know. Rebuilding a Sketch from the fused
    faces is exact: the fuse has already been done.
    """
    from build123d import Sketch

    fused = _union(cells)
    if fused is None:
        return None
    if not hasattr(fused, "faces"):
        fused = Sketch(list(fused))
    return Sketch(fused.faces())


# ===========================================================================================
# Deterministic scatter
# ===========================================================================================

def poisson_points(r_out, n, min_dist, jitter_seed, *, r_in=0.0, keepouts=(), clearance=0.0,
                   max_tries=20000):
    """`n` points in an annulus, no two closer than `min_dist`, from an integer seed.

    Its own generator rather than `random`, so the answer cannot move when a Python version
    changes what `random.seed` does with the Mersenne Twister. Same seed, same points, forever.
    """
    state = (jitter_seed * 2654435761 + 1) & 0xFFFFFFFF

    def rnd():
        nonlocal state
        state ^= (state << 13) & 0xFFFFFFFF
        state ^= state >> 17
        state ^= (state << 5) & 0xFFFFFFFF
        return state / 0xFFFFFFFF

    pts = []
    tries = 0
    while len(pts) < n and tries < max_tries:
        tries += 1
        # sqrt on the radius, or every point piles into the middle.
        rr = math.sqrt(r_in * r_in + rnd() * (r_out * r_out - r_in * r_in))
        aa = rnd() * 2.0 * math.pi
        x, y = rr * math.cos(aa), rr * math.sin(aa)
        if any(math.hypot(x - kx, y - ky) < kr + clearance for kx, ky, kr in keepouts):
            continue
        if any(math.hypot(x - px, y - py) < min_dist for px, py in pts):
            continue
        pts.append((x, y))
    if len(pts) < n:
        raise PatternError(
            f"could only place {len(pts)} of {n} points at min_dist {min_dist} in "
            f"r {r_in}..{r_out} after {tries} tries; ask for fewer or space them closer")
    return pts


# ===========================================================================================
# Generators · each returns a CUTTER to subtract
# ===========================================================================================

def hex_lattice(r_out, thickness, cell, wall, *, r_in=0.0, centre=(0.0, 0.0), keepouts=(),
                clearance=0.6, corner=0.0, z0=0.0, phase_deg=0.0, outline=None):
    """Honeycomb. `cell` is the across-flats size of a hole, `wall` the ligament between them.

    Hexagons sit point-up on a triangular lattice, which is the orientation that has no flat
    ceiling anywhere: cut through a vertical wall this pattern is self-supporting, and cut
    through a flat plate it is simply a set of vertical holes. Both are free to print.

    PASS `outline`. It is the plate's own cross-section from `outline_at`, and it REPLACES
    `r_out` as the boundary: the field is tiled over the outline's bounding box and a cell
    survives only if it fits entirely inside the outline eroded by `clearance`. Without it this
    clips against a circle, and a circle is the wrong shape for a plate with arms or lobes.
    """
    if cell <= 0:
        raise PatternError("cell must be positive")
    circum = cell / math.sqrt(3.0)                   # across-flats = sqrt(3) * circumradius
    pitch = cell + wall
    if pitch <= 0:
        raise PatternError(f"cell {cell} and wall {wall} give a non-positive pitch")
    row = pitch * math.sqrt(3.0) / 2.0

    tile_c, reach = _tiling(outline, r_out, centre)
    keep = erode(outline, clearance) if outline is not None else None

    # THE BOOLEAN IS EXACT AND IT IS NOT CHEAP, so it is only asked where it can change the
    # answer, and both shortcuts around it are exact rather than approximate.
    #
    #   centre outside `keep`            REJECT. A cell whose own centre is off the region
    #                                    cannot be entirely on it. This is what throws away
    #                                    everything in the tiling box that is not on the plate,
    #                                    and it is most of them: a 3-arm plate fills about a
    #                                    fifth of its bounding box.
    #   centre inside `keep` eroded      ACCEPT. Every hex here has the same circumradius, so a
    #   again by the circumradius        centre that far in cannot reach the edge from where it
    #                                    stands.
    #   anything left                    BOOLEAN. Only the ring of cells straddling the
    #                                    boundary, a few dozen rather than a few thousand.
    #
    # Without the reject the first version ran a subtraction for every cell in the bounding box
    # and a single plate took over a quarter of an hour. The answer was identical, which is the
    # point: these are shortcuts past work, not past correctness.
    in_keep = _inside_sketch(keep) if keep is not None else None
    core = None
    if keep is not None:
        try:
            core = erode(keep, circum)
        except PatternError:
            core = None
    in_core = _inside_sketch(core) if core is not None else None

    cells = []
    n_rows = int(math.ceil(2.2 * reach / row)) + 2
    n_cols = int(math.ceil(2.2 * reach / pitch)) + 2
    for j in range(-n_rows, n_rows + 1):
        for i in range(-n_cols, n_cols + 1):
            x = tile_c[0] + i * pitch + (pitch / 2.0 if j % 2 else 0.0)
            y = tile_c[1] + j * row
            if keep is None:
                ok, _why = _clear_of(x, y, circum, keepouts, clearance, r_in, r_out, centre)
                if not ok:
                    continue
            else:
                if not in_keep(x, y):
                    continue
                ok, _why = _clear_of(x, y, circum, keepouts, clearance, r_in,
                                     float("inf"), tile_c)
                if not ok:
                    continue
            sk = Pos(x, y) * Rot(Z=90.0 + phase_deg) * RegularPolygon(
                radius=circum, side_count=6, mode=Mode.PRIVATE)
            if keep is not None and not (in_core is not None and in_core(x, y)):
                if not _fits_inside(sk, keep):
                    continue
            cells.append(rounded(sk, corner) if corner else sk)

    if not cells:
        raise PatternError("every hex cell was dropped; the keep-outs leave nowhere to cut")
    return Pos(0, 0, z0) * extrude(_sketch_union(cells), amount=thickness)


def _inside_sketch(sk, thin=0.1):
    """A point-in-material test for a 2D sketch, via a thin extrusion of it.

    THE PROBE HEIGHT IS READ OFF THE SLAB, never assumed to be half the thickness. `extrude`
    follows the face's own normal, and an outline sectioned off a solid comes back with its
    normal pointing DOWN, because it was the underside of the section. So the slab lands on
    z -0.1 .. 0 and every probe at +0.05 answers "air", which is a test that says no to
    everything and looks exactly like a plate with nowhere left to cut.
    """
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    slab = extrude(sk, amount=thin)
    solids = slab.solids()
    if not solids:
        raise PatternError("the outline did not extrude into anything to probe")
    bb = slab.bounding_box()
    z_probe = (bb.min.Z + bb.max.Z) / 2.0
    cls = [BRepClass3d_SolidClassifier(s.wrapped) for s in solids]

    def inside(x, y):
        p = gp_Pnt(x, y, z_probe)
        for c in cls:
            c.Perform(p, 1e-7)
            if c.State() == TopAbs_IN:
                return True
        return False
    return inside


def web(r_out, thickness, n_spokes, hub_r, rim_r, wall, *, keepouts=(), clearance=0.6,
        corner=1.2, phase_deg=0.0, z0=0.0, outline=None):
    """Spokes and a rim: the cut is everything that is NOT the web.

    This is the one that reads as engineered rather than decorative, and it is the right answer
    for a plate that carries a bearing load, because the spokes run straight from the hub to
    the rim in pure tension and compression.
    """
    if not (0 <= hub_r < rim_r <= r_out):
        raise PatternError(f"need 0 <= hub_r {hub_r} < rim_r {rim_r} <= r_out {r_out}")
    if wall <= 0:
        raise PatternError("spoke wall must be positive")

    ring = Circle(rim_r, mode=Mode.PRIVATE) - Circle(hub_r, mode=Mode.PRIVATE)
    for k in range(n_spokes):
        a = phase_deg + 360.0 * k / n_spokes
        # A spoke of constant WIDTH, not constant angle: the window's sides stay parallel so
        # the spoke does not go spindly at the hub, which is exactly where it is worked hardest.
        # `_rect` already runs from the origin outward, so it is NOT shifted again here. Placing
        # it at rim_r/2 as well left the inner half of the annulus uncut, which severed the hub
        # from the rim and read as a two-solid plate.
        ring -= Rot(Z=a) * _rect(rim_r + 0.1, wall)

    inside = erode(outline, clearance) if outline is not None else None
    keep = []
    for f in ring.faces():
        if inside is not None:
            if not _fits_inside(f, inside):
                continue
            ok, _why = _face_clear(f, keepouts, clearance, 0.0, float("inf"))
        else:
            ok, _why = _face_clear(f, keepouts, clearance, 0.0, r_out)
        if ok:
            keep.append(rounded(f, corner) if corner else f)
    if not keep:
        raise PatternError("every web window was dropped by the keep-outs")
    return Pos(0, 0, z0) * extrude(_sketch_union(keep), amount=thickness)


def _rect(length, width):
    """A rectangle from (0,-w/2) to (length, w/2), as a sketch. Placed by the caller."""
    from build123d import Rectangle
    return Pos(length / 2.0, 0) * Rectangle(length, width, mode=Mode.PRIVATE)


def voronoi(r_out, thickness, n_cells, wall, seed_points, *, r_in=0.0, keepouts=(),
            clearance=0.6, corner=0.5, z0=0.0, outline=None):
    """Organic cells. The seed points are an ARGUMENT, never generated here.

    A random scatter makes a part that is different every build, and a part that changes between
    the gate and the delivery has not been verified, it has been described. Use `poisson_points`
    with a fixed integer seed to make them, and keep the seed in the project's params.
    """
    if len(seed_points) != n_cells:
        raise PatternError(f"{n_cells} cells asked for but {len(seed_points)} seed points given")
    if wall <= 0:
        raise PatternError("wall must be positive")

    # Ghost seeds ringing the field, so the outer cells are bounded rather than running to
    # infinity. Without them a boundary cell's polygon has no far side to clip against.
    #
    # The ring has to sit JUST outside the plate. Parked far away (2.4 x r_out on the first
    # version) the outer cells came back enormous, every one of them reached past the rim, and
    # the keep-out rule then dropped the entire field and raised. A ghost at 1.06 x r_out puts
    # the outer bisector at about 1.03 x r_out, so the cells are bounded near the rim and the
    # clearance rule decides which of them survive, which is the decision it is there to make.
    ghosts = [(1.06 * r_out * math.cos(math.radians(a)), 1.06 * r_out * math.sin(math.radians(a)))
              for a in range(0, 360, 12)]
    field = list(seed_points) + ghosts
    inside = erode(outline, clearance) if outline is not None else None

    cells = []
    big = 3.0 * r_out
    for idx, (sx, sy) in enumerate(seed_points):
        poly = [(-big, -big), (big, -big), (big, big), (-big, big)]
        for jdx, (tx, ty) in enumerate(field):
            if jdx == idx:
                continue
            dx, dy = tx - sx, ty - sy
            d = math.hypot(dx, dy)
            if d < 1e-9:
                raise PatternError(f"two seed points coincide at ({sx:.3f}, {sy:.3f})")
            nx, ny = dx / d, dy / d
            # The bisector, moved toward this seed by half the wall, so the gap left between
            # two neighbouring cells is exactly `wall` rather than zero.
            c = (nx * (sx + tx) + ny * (sy + ty)) / 2.0 - wall / 2.0
            poly = _clip(poly, nx, ny, c)
            if len(poly) < 3:
                break
        if len(poly) < 3:
            continue
        sk = make_face(Polyline(*[(p[0], p[1], 0.0) for p in poly], close=True),
                       mode=Mode.PRIVATE)
        if inside is not None:
            if not _fits_inside(sk, inside):
                continue
            ok, _why = _face_clear(sk, keepouts, clearance, r_in, float("inf"))
        else:
            ok, _why = _face_clear(sk, keepouts, clearance, r_in, r_out)
        if not ok:
            continue
        cells.append(rounded(sk, corner) if corner else sk)

    if not cells:
        raise PatternError("every voronoi cell was dropped; nothing left to cut")
    return Pos(0, 0, z0) * extrude(_sketch_union(cells), amount=thickness)


def _clip(poly, nx, ny, c):
    """Sutherland-Hodgman against the half-plane n.p <= c."""
    out = []
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        da = nx * ax + ny * ay - c
        db = nx * bx + ny * by - c
        if da <= 0:
            out.append((ax, ay))
        if (da < 0 < db) or (db < 0 < da):
            t = da / (da - db)
            out.append((ax + t * (bx - ax), ay + t * (by - ay)))
    return out


def swept_slots(r_in, r_out, thickness, n, width, sweep_deg, *, ease=1.0, phase_deg=0.0,
                keepouts=(), clearance=0.6, samples=26, z0=0.0, outline=None):
    """`n` curved slots sweeping from r_in to r_out, like an impeller.

    r_in and r_out are the slot's OWN extreme radii, caps included, so a keep-out sum is
    something you can do in your head rather than having to add half a width back on.

    WHY A SLOT ON A ROTOR IS NEVER DROPPED, ONLY REFUSED
    A rotor is a flywheel and its pattern is what keeps it balanced: n identical slots at 360/n
    cancel exactly, and n-1 of them do not. So where `hex_lattice` drops a cell that fouls
    something, this raises. Dropping one here would hand back a part that is quietly out of
    balance, which is the failure the design exists to avoid.
    """
    if n < 2:
        raise PatternError("a swept pattern needs at least two slots to stay balanced")
    if width <= 0 or r_in <= 0 or r_out <= r_in + width:
        raise PatternError(f"bad slot: r {r_in}..{r_out} at width {width}")

    ra, rb = r_in + width / 2.0, r_out - width / 2.0
    half = width / 2.0

    def path(s):
        """Centreline point at s in 0..1, and the unit normal to it."""
        r = ra + (rb - ra) * s
        a = math.radians(sweep_deg) * (s ** ease)
        return r * math.cos(a), r * math.sin(a)

    pts = [path(i / (samples - 1)) for i in range(samples)]

    def normal(i):
        x0, y0 = pts[max(0, i - 1)]
        x1, y1 = pts[min(samples - 1, i + 1)]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        if L < 1e-12:
            raise PatternError("degenerate slot path")
        return -dy / L, dx / L

    right = [(pts[i][0] - normal(i)[0] * half, pts[i][1] - normal(i)[1] * half, 0.0)
             for i in range(samples)]
    left = [(pts[i][0] + normal(i)[0] * half, pts[i][1] + normal(i)[1] * half, 0.0)
            for i in range(samples)]

    def cap(centre, frm, steps=11):
        """Semicircular end cap, swept by ROTATING the start offset, never by two atan2s.

        The two ends of a cap are exactly 180 degrees apart, which is the one case where "go
        the short way round" has no answer: the first version compared two atan2 angles, the
        difference came out at exactly -pi, and the arc was as likely to fold back through the
        slot as to go round the end of it. A folded cap still makes a face and still extrudes,
        and the plate it cut came back measuring a 0.071 mm ligament out of nothing.

        Rotating the offset vector by +180 is unambiguous. With the normal taken as
        perp(tangent) = (-ty, tx), rotating +90 from +n lands on -t and from -n lands on +t, so
        the same +180 sweep rounds the inner end backwards and the outer end forwards, which is
        what each of them needs.
        """
        vx, vy = frm[0] - centre[0], frm[1] - centre[1]
        out = []
        for k in range(steps):
            a = math.pi * k / (steps - 1)
            c, s = math.cos(a), math.sin(a)
            out.append((centre[0] + vx * c - vy * s, centre[1] + vx * s + vy * c, 0.0))
        return out

    outer = cap(pts[-1], right[-1])
    inner = cap(pts[0], left[0])
    face = make_face([Spline(*right, mode=Mode.PRIVATE),
                      Spline(*outer, mode=Mode.PRIVATE),
                      Spline(*list(reversed(left)), mode=Mode.PRIVATE),
                      Spline(*inner, mode=Mode.PRIVATE)], mode=Mode.PRIVATE)

    # Refuse, do not drop: check the whole swept band against every keep-out, and against the
    # plate's own edge if one was given. A rotor is normally round so `outline` is normally
    # nothing here, but a swept pattern on a shaped plate has exactly the same way of going
    # wrong as a hex field, and the answer must not be "drop the slot": eleven slots where
    # twelve were intended is a flywheel that is quietly out of balance.
    in_plate = _inside_sketch(erode(outline, clearance)) if outline is not None else None
    for i in range(samples):
        for k in range(n):
            a = math.radians(phase_deg + 360.0 * k / n)
            x = pts[i][0] * math.cos(a) - pts[i][1] * math.sin(a)
            y = pts[i][0] * math.sin(a) + pts[i][1] * math.cos(a)
            for kx, ky, kr in keepouts:
                gap = math.hypot(x - kx, y - ky) - half - kr
                if gap < clearance:
                    raise PatternError(
                        f"slot {k} passes {gap:.3f} mm from the keep-out at "
                        f"({kx:.2f}, {ky:.2f}) r{kr:.2f}; wanted {clearance:.3f}. "
                        f"Move the slot, do not drop it: n-1 slots is an unbalanced rotor")
            if in_plate is not None:
                # Both EDGES of the slot, not just its centreline: a slot can have its centre
                # comfortably on the plate and still hang half its width off the side.
                nvx, nvy = normal(i)
                for s in (-1.0, 0.0, 1.0):
                    ux = pts[i][0] + s * half * nvx
                    uy = pts[i][1] + s * half * nvy
                    px = ux * math.cos(a) - uy * math.sin(a)
                    py = ux * math.sin(a) + uy * math.cos(a)
                    if not in_plate(px, py):
                        raise PatternError(
                            f"slot {k} runs off the edge of the plate at "
                            f"({px:.2f}, {py:.2f}). Shorten every slot, do not drop this one")

    solid = extrude(face, amount=thickness)
    return Pos(0, 0, z0) * _union([Rot(Z=phase_deg + 360.0 * k / n) * solid for k in range(n)])


def wall_slots(r_wall, r_from, thickness, n, width, height, *, phase_deg=0.0, skip_deg=(),
               skip_half_width=0.0, z_mid=0.0, radial_over=2.0):
    """Vertical slots through a CYLINDRICAL wall, obround, cut radially.

    A window in a vertical wall is the one pattern that has to think about its own ceiling. A
    flat-topped window leaves a horizontal downward face spanning the whole opening; an obround
    one leaves a half cylinder, which is an arch, and an arch over a 3 mm wall is a bridge every
    slicer already handles. The pose is not an afterthought, it decides the
    shape.

    `skip_deg` names angles that are already occupied (a boss, an arm), and any slot whose
    centre falls within `skip_half_width` of one is left out.

    `r_from` IS NOT OPTIONAL, and it is why this signature is the shape it is. The first
    version built each cutter as a cylinder centred on the origin, so every slot reached from
    -r to +r and swept straight through the far side of the ring, the hub and the arms on its
    way. On one ring that took 6777 mm3 where the slots themselves are worth 1500, and the
    part still came back as ONE solid with the right bounding box, which is exactly how a cut
    like this gets shipped. A wall slot must be told which wall it is cutting.
    """
    if height <= width:
        raise PatternError(f"an obround slot needs height {height} > width {width}")
    r_to = r_wall + radial_over
    if r_from >= r_to:
        raise PatternError(f"r_from {r_from} is not inside the wall at {r_wall}")
    L = r_to - r_from
    mid_r = (r_from + r_to) / 2.0
    body_h = height - width
    cut = None
    for k in range(n):
        a = phase_deg + 360.0 * k / n
        if any(abs(((a - s + 180.0) % 360.0) - 180.0) <= skip_half_width for s in skip_deg):
            continue
        pill = Pos(mid_r, 0, 0) * Rot(Y=90) * Cylinder(radius=width / 2.0, height=L)
        top = Pos(0, 0, z_mid + body_h / 2.0) * pill
        bot = Pos(0, 0, z_mid - body_h / 2.0) * pill
        from build123d import Box
        mid = Pos(mid_r, 0, z_mid) * Box(L, width, body_h)
        one = Rot(Z=a) * (top + bot + mid)
        cut = one if cut is None else cut + one
    if cut is None:
        raise PatternError("every wall slot was skipped")
    return cut


# ===========================================================================================
# Measurement · the pattern is judged on the finished solid, never on its arguments
# ===========================================================================================

def _inside_fn(shape):
    """A point-in-material test that works whatever build123d hands back.

    BRepClass3d_SolidClassifier takes a SOLID. Give it a Compound, which is what a boolean or
    an imported STEP often is, and it does not complain: it answers OUT for every point in the
    universe, including points buried in metal. That is a silent failure in the one primitive
    every measurement in this module rests on, so it is resolved here once, and a shape with no
    solids in it raises rather than reading as empty space.
    """
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    solids = shape.solids()
    if not solids:
        raise PatternError("nothing to probe: this shape holds no solids at all")
    classifiers = [BRepClass3d_SolidClassifier(s.wrapped) for s in solids]

    def inside(x, y, z):
        p = gp_Pnt(x, y, z)
        for cl in classifiers:
            cl.Perform(p, 1e-7)
            if cl.State() == TopAbs_IN:
                return True
        return False
    return inside


def measure_min_wall(solid, *, max_probe=4.0, samples=4, tol=0.02, min_face_area=0.05):
    """The narrowest ligament actually left, measured by probing INTO the finished solid.

    Every vertical face is sampled, and from each sample the solid is probed along the inward
    normal until it runs out of material. That distance is the local wall. It is a measurement,
    not a restatement of the `wall` argument, and the two do not agree: on a real plate the
    narrowest place is usually the gap between the outermost cell and the rim, which no
    argument to the generator ever named.

    Returns (min_wall, where). `max_probe` bounds the work: anything thicker than that is not
    the narrowest thing on the part and is abandoned after one classification.
    """
    inside = _inside_fn(solid)

    best, where = float("inf"), None
    for f in solid.faces():
        if f.area < min_face_area:
            continue
        for i in range(samples):
            for j in range(samples):
                u = (i + 0.5) / samples
                v = (j + 0.5) / samples
                try:
                    p = f.position_at(u, v)
                    nrm = f.normal_at(p)
                except Exception:
                    continue
                if abs(nrm.Z) > 0.05:                 # only probe sideways
                    continue
                nx, ny = nrm.X, nrm.Y
                L = math.hypot(nx, ny)
                if L < 1e-9:
                    continue
                nx, ny = nx / L, ny / L
                # Step off the surface first: a point exactly ON the boundary is neither.
                if not inside(p.X - nx * 1e-3, p.Y - ny * 1e-3, p.Z):
                    continue
                if inside(p.X - nx * max_probe, p.Y - ny * max_probe, p.Z):
                    continue                          # thicker than we care about
                lo, hi = 1e-3, max_probe
                for _ in range(9):
                    mid = (lo + hi) / 2.0
                    if inside(p.X - nx * mid, p.Y - ny * mid, p.Z):
                        lo = mid
                    else:
                        hi = mid
                if hi < best:
                    best, where = hi, (round(p.X, 2), round(p.Y, 2), round(p.Z, 2))
                if best < tol:
                    return best, where
    return best, where


def guard_intact(solid, guards, *, steps=72, depth_steps=3):
    """Is the material immediately around each guarded circle still there?

    A guard is `(x, y, r, band)`: the annulus from r to r + band must be solid all the way
    round. This is the check that catches a pattern laid over a bore, which nothing else can
    see. A cell that swallows a bore leaves a plate that is still one solid, still has fat
    ligaments everywhere else, and has quietly destroyed the only feature on it that has a job.

    Returns (ok, worst) where worst is (x, y, r, band) of the first guard found breached.
    """
    inside = _inside_fn(solid)
    zc = solid.bounding_box().center().Z

    for (gx, gy, gr, band) in guards:
        for i in range(steps):
            a = 2.0 * math.pi * i / steps
            for k in range(1, depth_steps + 1):
                rr = gr + band * k / (depth_steps + 1.0)
                if not inside(gx + rr * math.cos(a), gy + rr * math.sin(a), zc):
                    return False, (gx, gy, gr, band)
    return True, None


def edge_intact(plate_before, plate_after, *, z=None, tol=0.005, name="plate"):
    """Did the pattern touch the plate's SILHOUETTE? All sides should stay solid.

    Section both plates and compare the OUTER wire, holes ignored. A pattern that stayed inside
    changes nothing about it: same length, same enclosed area, to the last decimal. A cell that
    bit the edge replaces a smooth run of boundary with a scallop, which LENGTHENS the outer
    wire while barely denting the area, so the perimeter is the sharp signal and the area is
    the confirming one. Both are reported either way.

    This is deliberately a different question from `check_pattern`. A scalloped plate is still
    one solid, still has fat ligaments everywhere, and passes every other check.
    Nothing else here can see it.
    """
    ob = outline_at(plate_before, z)
    oa = outline_at(plate_after, z)

    def silhouette(sk):
        per, area = 0.0, 0.0
        for f in sk.faces():
            w = f.outer_wire()
            per += w.length
            area += make_face(w, mode=Mode.PRIVATE).area
        return per, area

    pb, ab = silhouette(ob)
    pa, aa = silhouette(oa)
    d_per = pa - pb
    d_area = ab - aa
    ok = abs(d_per) <= tol * pb and abs(d_area) <= tol * ab
    r = {"ok": ok, "perimeter_before": pb, "perimeter_after": pa, "perimeter_delta": d_per,
         "area_before": ab, "area_after": aa, "area_lost": d_area,
         "scallop_pct": 100.0 * d_per / pb if pb else 0.0}
    print(f"[{'  ok  ' if ok else ' FAIL '}] {name:<22} silhouette {pb:.2f} -> {pa:.2f} mm "
          f"({d_per:+.3f}, {r['scallop_pct']:+.2f} %)   "
          f"{'edge is solid' if ok else f'EDGE EATEN, {d_area:.2f} mm2 gone'}")
    return ok, r


def check_pattern(plate_before, plate_after, min_ligament, *, name="plate", pose=None,
                  guards=(), max_probe=None, verbose=True):
    """Did the pattern leave a printable part? Solids first, then material, then the ligament.

    `pose` is the part as it will be PRINTED, for the island reading. Pass it: the design frame may
    be another way up.
    """
    from . import printability as PR

    v0 = PR.precise_volume(plate_before)
    v1 = PR.precise_volume(plate_after)
    solids = len(plate_after.solids())
    mw, where = measure_min_wall(plate_after,
                                 max_probe=max_probe or max(4.0, 3.0 * min_ligament))
    r = {
        "solids": solids,
        "volume_before": v0,
        "volume_after": v1,
        "removed_pct": 100.0 * (v0 - v1) / v0 if v0 else 0.0,
        "min_wall": mw,
        "min_wall_at": where,
        "min_ligament": min_ligament,
    }
    ok = solids == 1 and mw >= min_ligament - 1e-6

    if guards:
        g_ok, breached = guard_intact(plate_after, guards)
        r["guards_intact"] = g_ok
        r["guard_breached"] = breached
        ok = ok and g_ok

    if pose is not None:
        p_ok, pr = PR.check_part(name, pose, verbose=False)
        r["island_area"] = pr["island_area"]
        r["bridge_area"] = pr["bridge_area"]
        r["degenerate"] = pr["degenerate"]
        ok = ok and p_ok
    r["ok"] = ok

    if verbose:
        bits = [f"{solids} solid", f"-{r['removed_pct']:.1f} %",
                f"min wall {mw:.3f} (want {min_ligament:.2f})"]
        if "guards_intact" in r and not r["guards_intact"]:
            bits.append(f"GUARD BREACHED at {r['guard_breached']}")
        if "island_area" in r:
            bits.append(f"islands {r['island_area']:.2f} mm2")
            if r["degenerate"]:
                bits.append(f"DEGENERATE x{r['degenerate']}")
        print(f"[{'  ok  ' if ok else ' FAIL '}] {name:<22} " + "   ".join(bits))
    return ok, r


# ===========================================================================================
# Self-check · the negative controls are the point. A pattern checker that cannot see a
# severed plate is decoration, and this file's whole job is to not sever plates.
# ===========================================================================================

def _self_check():
    from build123d import Cylinder as Cyl

    from . import printability as _PR
    PR0_vol = _PR.precise_volume

    fails = []

    def want(good, label, evidence=""):
        print(f"[{'  ok  ' if good else ' FAIL '}] {label}" + (f"   {evidence}" if evidence else ""),
              flush=True)
        if not good:
            fails.append(label)

    print("PATTERNS self-check")
    print()

    T = 3.0
    R_OUT, R_BORE = 30.0, 6.0

    def disc():
        d = Pos(0, 0, T / 2) * Cyl(radius=R_OUT, height=T)
        d -= Pos(0, 0, T / 2) * Cyl(radius=R_BORE, height=T * 3)
        return d

    # --- the everyday case: a hex lattice on a plain disc -----------------------------------
    print("--- hex lattice on a bored disc " + "-" * 44)
    cut = hex_lattice(R_OUT, T * 3, cell=4.5, wall=1.6, r_in=R_BORE, clearance=1.0, corner=0.5,
                      z0=-T)
    plate = disc() - cut
    ok, r = check_pattern(disc(), plate, 1.5, name="hex plate", pose=plate)
    want(ok, "a hex lattice leaves ONE solid and prints support-free",
         f"{r['solids']} solid, -{r['removed_pct']:.1f} %, "
         f"islands {r.get('island_area', 0):.2f} mm2")

    # CALIBRATION. On a lattice the ligament is known by construction: neighbours sit `cell +
    # wall` apart on a triangular lattice, so the narrowest wall on the finished plate is
    # exactly `wall`. The probe has to AGREE with that, or it is not measuring anything.
    want(abs(r["min_wall"] - 1.6) < 0.02,
         "the probe agrees with a ligament that is known by construction",
         f"asked 1.600, measured {r['min_wall']:.3f} at {r['min_wall_at']}")

    # --- negative control: a lattice that severs the plate -----------------------------------
    print()
    print("--- negative controls, every one of these MUST fail its check " + "-" * 14)
    # Cells driven into each other by a NEGATIVE wall, 
    # overlapping cells fuse into one continuous annular blob and the hub leaves with it.
    lap = hex_lattice(R_OUT, T * 3, cell=5.0, wall=-1.2, r_in=R_BORE, clearance=0.6, z0=-T)
    severed = disc() - lap
    ok_sev, r_sev = check_pattern(disc(), severed, 1.2, name="severed", verbose=False)
    want(not ok_sev and r_sev["solids"] > 1,
         "cells driven into each other SEVER the plate and it is caught",
         f"{r_sev['solids']} loose solids from what should be one plate")

    # --- negative control: wall driven to zero ------------------------------------------------
    thin = hex_lattice(R_OUT, T * 3, cell=4.5, wall=0.25, r_in=R_BORE, clearance=1.0, z0=-T)
    thin_plate = disc() - thin
    ok_thin, r_thin = check_pattern(disc(), thin_plate, 1.5, name="thin", verbose=False)
    want(not ok_thin and r_thin["min_wall"] < 1.5,
         "a wall driven down to 0.25 is REJECTED, with the MEASURED number",
         f"measured {r_thin['min_wall']:.3f} mm against a 1.50 floor")

    # --- negative control: a pattern laid over a bore with no keep-out -------------------------
    # This is the one that no ligament measurement can see. The cells swallow the bore, the
    # plate is still ONE solid, every remaining wall is still a fat 1.6, and the only feature on
    # the part with a job to do has been destroyed. Only a guard on the bore itself catches it.
    bore_guard = [(0.0, 0.0, R_BORE, 1.5)]
    over = hex_lattice(R_OUT, T * 3, cell=4.5, wall=1.6, r_in=0.0, clearance=1.0, z0=-T)
    holed = disc() - over
    ok_bore, r_bore = check_pattern(disc(), holed, 1.5, name="into the bore",
                                    guards=bore_guard, verbose=False)
    want(not ok_bore and not r_bore["guards_intact"],
         "a lattice with NO bore keep-out breaks into the bore and the guard catches it",
         f"{r_bore['solids']} solid and min wall {r_bore['min_wall']:.3f}, "
         f"both innocent; the guard is what fails")
    # And the same guard must PASS on the plate that did keep its bore clear, or it is a check
    # that always says no.
    g_ok, _ = guard_intact(plate, bore_guard)
    want(g_ok, "the same guard passes on the plate that kept its keep-out",
         "so the guard can tell the two apart")

    # --- negative control: a cell laid exactly tangent to a keep-out ---------------------------
    # The tangency that makes a non-manifold STL is an EXACT touch, not a near miss, so the
    # control has to be exact: a keep-out whose edge lands precisely on a cell's circumcircle.
    # The pair of calls is the point. Pulled back by a hair over the clearance the cell must
    # SURVIVE, and at zero gap it must be gone. One call on its own proves nothing.
    # It is ONE named cell that is watched, not the total count: a keep-out big enough to graze
    # one cell grazes its neighbours too, so a count moves for several reasons at once and
    # proves none of them.
    circum = 4.5 / math.sqrt(3.0)
    cell_x = 3.0 * (4.5 + 1.6)                  # a lattice cell centre, well clear of bore and rim
    kr = 2.0

    def has_cell_at(x, keepouts):
        cut = hex_lattice(R_OUT, T, cell=4.5, wall=1.6, r_in=R_BORE, clearance=1.0,
                          keepouts=keepouts)
        return any(abs(s.center().X - x) < 0.05 and abs(s.center().Y) < 0.05
                   for s in cut.solids())

    free = has_cell_at(cell_x, [])
    tangent = has_cell_at(cell_x, [(cell_x + circum + kr, 0.0, kr)])
    pulled = has_cell_at(cell_x, [(cell_x + circum + kr + 1.01, 0.0, kr)])
    want(free and not tangent and pulled,
         "a cell EXACTLY tangent to a keep-out is dropped, and the same cell 0.01 clear is kept",
         f"the cell at x={cell_x:.1f}: free {free}, at zero gap {tangent}, "
         f"pulled 0.01 past the clearance {pulled}")

    # --- a plate that is NOT a circle ----------------------------------------------------------
    #
    # Three 15 mm arms on a hub. Every
    # cell below sits comfortably inside the plate's bounding circle, so the old boundary test
    # had nothing to say about any of them. What decides it is whether the cell fits inside the
    # ARM, and the pair of calls is the point: the same cell, moved 6 mm inboard, must survive.
    print()
    print("--- clipping against a plate that is not a circle " + "-" * 26)
    ARM_W, ARM_R, HUB_R, PT = 15.0, 34.0, 11.0, 4.0
    arm_half = ARM_W / 2.0

    def three_arm():
        p = Pos(0, 0, PT / 2) * Cyl(radius=HUB_R, height=PT)
        for k in range(3):
            p += (Rot(Z=120.0 * k) * Pos(ARM_R / 2, 0, PT / 2)
                  * __import__("build123d").Box(ARM_R, ARM_W, PT))
            p += (Rot(Z=120.0 * k) * Pos(ARM_R, 0, PT / 2)
                  * Cyl(radius=arm_half, height=PT))
        return p

    star = three_arm()
    ol = outline_at(star, PT / 2)
    HEX, HW, CLR = 4.5, 1.6, 1.0
    circum_h = HEX / math.sqrt(3.0)

    def cell_survives(at, use_outline):
        cut = hex_lattice(60.0, PT * 3, cell=HEX, wall=HW, clearance=CLR, centre=at, z0=-PT,
                          outline=ol if use_outline else None)
        return any(abs(s.center().X - at[0]) < 0.05 and abs(s.center().Y - at[1]) < 0.05
                   for s in cut.solids())

    # y = 6.0 puts the cell's own circumcircle out to 8.60 on an arm whose edge is at 7.50, so
    # it is 1.10 mm over the side before the clearance is even counted.
    straddle = (25.0, 6.0)
    inboard = (25.0, 0.0)
    old_straddle = cell_survives(straddle, False)
    new_straddle = cell_survives(straddle, True)
    new_inboard = cell_survives(inboard, True)
    want(old_straddle and not new_straddle and new_inboard,
         "a cell straddling a 15 mm arm's edge is DROPPED, and the same cell inboard is KEPT",
         f"the cell at {straddle} reaches y {6.0 + circum_h:.2f} on an arm whose edge is "
         f"{arm_half:.2f}: kept by the old circle test, dropped by the outline; "
         f"moved to {inboard} it survives")

    # AND THE WHOLE PLATE, measured on its silhouette rather than on one named cell.
    lat_old = hex_lattice(ARM_R + arm_half, PT * 3, cell=HEX, wall=HW, clearance=CLR,
                          corner=0.5, z0=-PT)
    lat_new = hex_lattice(ARM_R + arm_half, PT * 3, cell=HEX, wall=HW, clearance=CLR,
                          corner=0.5, z0=-PT, outline=ol)
    ok_old, r_old = edge_intact(star, star - lat_old, z=PT / 2, name="clipped to a circle")
    ok_new, r_new = edge_intact(star, star - lat_new, z=PT / 2, name="clipped to the outline")
    want((not ok_old) and ok_new,
         "the circle-clipped plate comes back SCALLOPED and the outline-clipped one does not",
         f"the old clip lengthens the silhouette by {r_old['perimeter_delta']:+.2f} mm "
         f"({r_old['scallop_pct']:+.1f} %) and eats {r_old['area_lost']:.1f} mm2 out of the "
         f"edge; the new one moves it {r_new['perimeter_delta']:+.4f} mm")

    # The clip must not be so timid it stops cutting. A pattern that drops everything near the
    # edge and calls it clean is a plain plate with a few holes in the middle.
    #
    # AND THE HONEST NUMBER IS SMALL, which is a design lesson rather than a defect. 139 cells
    # become 22, because a cell only fits where the plate is wide enough to hold ALL of it:
    # 4.5 across flats is 5.20 across corners, plus 1.0 of clearance each side, so it needs
    # 7.20 mm of solid width and a 15 mm arm has room for one file of them and no more. Every
    # one of the other 117 was hanging off an edge.
    #
    # So the cell has to be sized against the NARROWEST member being patterned, never against
    # the plate's overall size, and an arm this narrow is better left solid.
    v_star = PR0_vol(star)
    took_new = v_star - PR0_vol(star - lat_new)
    took_old = v_star - PR0_vol(star - lat_old)
    want(took_new > 0.06 * v_star,
         "and it still cuts a real pattern rather than refusing everything near the edge",
         f"{took_new:.0f} mm3 off a {v_star:.0f} mm3 plate, {100 * took_new / v_star:.1f} %, "
         f"in {len(lat_new.solids())} cells; the {len(lat_old.solids())} cells the circle "
         f"test kept took {took_old:.0f} and "
         f"{len(lat_old.solids()) - len(lat_new.solids())} of them were hanging off an edge")

    # --- swept slots refuse rather than unbalance ---------------------------------------------
    print()
    print("--- swept slots, web, voronoi " + "-" * 46)
    slots = swept_slots(9.0, 22.0, T * 3, n=10, width=3.0, sweep_deg=26.0, z0=-T,
                        keepouts=[(0, 0, R_BORE)], clearance=1.0)
    sw = disc() - slots
    ok_sw, r_sw = check_pattern(disc(), sw, 1.5, name="swept rotor", pose=sw,
                                guards=[(0.0, 0.0, R_BORE, 1.5)])
    want(ok_sw, "10 swept slots leave one balanced solid with its bore intact",
         f"-{r_sw['removed_pct']:.1f} %, min wall {r_sw['min_wall']:.3f}")

    # THE EMERGENT CASE, and the whole reason min_wall is measured rather than restated.
    #
    # Sizing this pattern by hand you would work out the slot-to-slot gap, because that is the
    # number the pattern controls: ten caps of radius 1.5 on a circle of radius 10.5 leave
    # 2 * 10.5 * sin(18) - 3.0 = 3.49 mm between neighbours. The probe does not return 3.49. It
    # returns the gap from the slots' inner ends to the plate's BORE, 9.0 - 6.0 = 3.0, which is
    # a quantity the pattern cannot know (it never saw the bore) and the plate cannot know (it
    # never saw the pattern). Nobody named it and it is the narrowest thing on the part.
    hand_sized = 2 * 10.5 * math.sin(math.radians(18.0)) - 3.0
    want(abs(r_sw["min_wall"] - 3.0) < 0.05 and abs(r_sw["min_wall"] - hand_sized) > 0.3,
         "on a swept plate min_wall is EMERGENT, and it is not the gap you would size by hand",
         f"measured {r_sw['min_wall']:.3f} at {r_sw['min_wall_at']} (r "
         f"{math.hypot(*r_sw['min_wall_at'][:2]):.2f}), which is the bore ligament 3.000, "
         f"not the slot-to-slot gap {hand_sized:.3f}")

    refused = False
    try:
        swept_slots(7.0, 22.0, T, n=10, width=3.0, sweep_deg=26.0,
                    keepouts=[(0, 0, R_BORE)], clearance=1.0)
    except PatternError:
        refused = True
    want(refused, "a swept slot that fouls a keep-out is REFUSED, never dropped",
         "dropping one of twelve would hand back an unbalanced rotor")

    webcut = web(R_OUT, T * 3, n_spokes=5, hub_r=9.0, rim_r=25.0, wall=4.0, z0=-T)
    wplate = disc() - webcut
    ok_w, r_w = check_pattern(disc(), wplate, 1.5, name="5 spoke web", pose=wplate)
    want(ok_w, "a 5 spoke web leaves one solid",
         f"{r_w['solids']} solid, -{r_w['removed_pct']:.1f} %")

    seeds = poisson_points(21.0, 14, min_dist=6.0, jitter_seed=7, r_in=10.0)
    seeds2 = poisson_points(21.0, 14, min_dist=6.0, jitter_seed=7, r_in=10.0)
    want(seeds == seeds2, "poisson_points is deterministic for a given seed",
         f"14 points, first {seeds[0][0]:.4f}, {seeds[0][1]:.4f}")
    want(poisson_points(21.0, 14, 6.0, 8, r_in=10.0) != seeds,
         "and a different seed gives different points")

    vcut = voronoi(R_OUT, T * 3, 14, wall=1.8, seed_points=seeds, r_in=R_BORE, clearance=1.2,
                   z0=-T)
    vplate = disc() - vcut
    ok_v, r_v = check_pattern(disc(), vplate, 1.4, name="voronoi", pose=vplate)
    want(ok_v, "a voronoi field leaves one solid",
         f"{r_v['solids']} solid, -{r_v['removed_pct']:.1f} %, "
         f"min wall {r_v['min_wall']:.3f}")

    # --- wall slots · the generator that shipped a cut straight through the far wall ----------
    print()
    print("--- vent slots through a ring wall " + "-" * 41)
    # A ring wall with a hub inside it, which is the shape a spider is. The slots must take
    # material out of the NEAR wall only, so the hub must come through untouched and the far
    # wall must still be there.
    RW_OD, RW_ID, RW_HUB, RW_T = 37.0, 34.0, 11.0, 10.0
    ring = (Pos(0, 0, RW_T / 2) * Cyl(radius=RW_OD, height=RW_T)
            - Pos(0, 0, RW_T / 2) * Cyl(radius=RW_ID, height=RW_T * 3))
    ring += Pos(0, 0, RW_T / 2) * Cyl(radius=RW_HUB, height=RW_T)
    for k in range(4):
        ring += Rot(Z=45 + 90 * k) * Pos(18, 0, RW_T / 2) * __import__(
            "build123d").Box(36, 7, RW_T)
    from . import printability as PR0
    v_ring = PR0.precise_volume(ring)
    vents = wall_slots(RW_OD, RW_ID - 1.0, RW_T, n=32, width=3.2, height=6.4,
                       skip_deg=[45.0 * k for k in range(8)], skip_half_width=1.0,
                       z_mid=RW_T / 2, radial_over=3.0)
    vented = ring - vents
    took = v_ring - PR0.precise_volume(vented)
    # 24 slots, each a 3.2 x 6.4 obround through a 3 mm wall.
    want_each = (3.2 * (6.4 - 3.2) + math.pi * 1.6 ** 2) * (RW_OD - RW_ID)
    want(len(vented.solids()) == 1 and abs(took - 24 * want_each) < 0.15 * 24 * want_each,
         "24 vent slots remove ONLY the near wall, and the arithmetic agrees",
         f"took {took:.0f} mm3, which is {took / 24:.1f} per slot against "
         f"{want_each:.1f} predicted for a {RW_OD - RW_ID:.0f} mm wall")

    # NEGATIVE CONTROL, and this is the one that was missing when the first version of
    # `wall_slots` swept a cutter from -r to +r and ate the hub on the way past. The hub is
    # nowhere near the ring, so a slot that reaches it has reached across the whole part.
    hub_ok, _ = guard_intact(vented, [(0.0, 0.0, 0.0, RW_HUB - 0.5)])
    swept = ring - wall_slots(RW_OD, -RW_OD - 3.0, RW_T, n=32, width=3.2, height=6.4,
                              skip_deg=[45.0 * k for k in range(8)], skip_half_width=1.0,
                              z_mid=RW_T / 2, radial_over=3.0)
    swept_hub_ok, _ = guard_intact(swept, [(0.0, 0.0, 0.0, RW_HUB - 0.5)])
    want(hub_ok and not swept_hub_ok,
         "a slot told to start on the far side DOES eat the hub, and the guard sees it",
         f"confined slots leave the hub intact; a cutter run from -{RW_OD + 3:.0f} takes "
         f"{PR0.precise_volume(vented) - PR0.precise_volume(swept):.0f} mm3 more out of it")

    # --- reproducibility: the same call twice is the same geometry -----------------------------
    print()
    print("--- reproducibility " + "-" * 56)
    from . import printability as PR
    a = disc() - hex_lattice(R_OUT, T * 3, cell=4.5, wall=1.6, r_in=R_BORE, clearance=1.0,
                             corner=0.5, z0=-T)
    b = disc() - hex_lattice(R_OUT, T * 3, cell=4.5, wall=1.6, r_in=R_BORE, clearance=1.0,
                             corner=0.5, z0=-T)
    dv = abs(PR.precise_volume(a) - PR.precise_volume(b))
    want(dv < 1e-9 and len(a.faces()) == len(b.faces()),
         "the same pattern built twice is the same geometry",
         f"volume delta {dv:.9f} mm3, {len(a.faces())} faces both times")

    print()
    if fails:
        print(f"PATTERNS SELF-CHECK FAILED · {len(fails)}:")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("PATTERNS SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_self_check())
