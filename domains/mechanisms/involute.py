"""INVOLUTE SPUR GEARS · the shared generator.

There is no gear primitive in build123d, so this makes one.

WHAT IT DOES DIFFERENTLY FROM A NAIVE GEAR SCRIPT
-------------------------------------------------
1. Tip and root circles are INPUTS, not derived from the tooth count. One planet
   blank may serve several different mates, so "addendum = 1 module" is not assumed; the
   caller passes the blank it wants and the flank is generated to fit inside it.
2. Profile shift is a first-class argument, and it moves the tooth thickness and the flank
   position, never the blank.
3. Below the base circle there is no involute to have. The flank drops radially and blends into
   the root with a real tangent arc, sized to whatever actually fits between the base circle and
   the root circle, and reported when it has to shrink.
4. Each flank is ONE spline edge, not a hundred-point polyline. A 25t gear comes out at ~100
   edges, which is what makes booleans on an assembly finish in seconds.

CONVENTIONS
    Gear axis is +Z, gear sits on z = 0, tooth 1 is centred on the +X axis.
    Angles in radians internally, degrees only at the build123d boundary.
"""

import math

from build123d import (
    CenterArc, Cylinder, Location, Mode, Pos, Spline, Vector, extrude, make_face,
)

__all__ = ["gear_blank", "spur_gear", "gear_facts", "GearError"]


class GearError(ValueError):
    pass


def _inv(a):
    return math.tan(a) - a


# ===========================================================================================
# Profile
# ===========================================================================================

class _Flank:
    """One gear's tooth geometry, in polar terms, centred on angle 0."""

    def __init__(self, z, m, alpha, x, ra, rf, thinning, root_fillet):
        self.z, self.m, self.alpha, self.x = z, m, alpha, x
        self.ra, self.rf = ra, rf
        self.r_ref = m * z / 2.0
        self.rb = self.r_ref * math.cos(alpha)

        if ra <= self.r_ref:
            raise GearError(f"{z}t: tip radius {ra:.3f} is inside the reference circle "
                            f"{self.r_ref:.3f}; there is no tooth")
        if rf >= ra:
            raise GearError(f"{z}t: root radius {rf:.3f} is not below the tip {ra:.3f}")

        # Tooth thickness on the reference circle, backlash already taken off.
        s = m * (math.pi / 2 + 2 * x * math.tan(alpha)) - thinning
        if s <= 0:
            raise GearError(f"{z}t: shift {x:+.3f} and thinning {thinning} leave no tooth")
        self.psi = s / (2 * self.r_ref)          # half tooth angle at the reference circle
        self.delta_b = self.psi + _inv(alpha)     # half angle where the involute meets the base

        if self.delta(ra) <= 0:
            raise GearError(f"{z}t: tooth comes to a point below the tip radius {ra:.3f}")

        self.root_fillet = self._fit_fillet(root_fillet)

    # -- polar helpers ----------------------------------------------------------------------

    def delta(self, r):
        """Half tooth angle at radius r. Below the base circle the flank goes radial."""
        if r <= self.rb:
            return self.delta_b
        return self.psi + _inv(self.alpha) - _inv(math.acos(self.rb / r))

    def point(self, r, side):
        """side = -1 right flank (lower angle), +1 left flank."""
        th = side * self.delta(r)
        return Vector(r * math.cos(th), r * math.sin(th), 0)

    def tangent(self, r, side):
        """Unit tangent pointing INWARD along the flank (toward the root)."""
        h = 1e-6
        p1 = self.point(min(r + h, self.ra), side)
        p0 = self.point(max(r - h, self.rf * 0.999), side)
        t = p0 - p1                      # inward
        return t / t.length

    # -- fillet -------------------------------------------------------------------------------

    def _fit_fillet(self, requested):
        """Largest fillet that fits, capped by the requested one.

        Two things can squeeze it: the radial run between the root circle and the base circle,
        and the angular gap between the two teeth that share this root.
        """
        caps = [requested]

        # Radial: the fillet's upper tangency must stay at or below the base circle, else it
        # would eat the working involute. Only binds when the root is below the base circle.
        if self.rf < self.rb:
            caps.append((self.rb ** 2 - self.rf ** 2) / (2 * self.rf))

        # Angular: two fillets share the root gap and must not run into each other.
        gap = 2 * math.pi / self.z - 2 * self.delta_b
        if gap <= 0:
            raise GearError(f"{self.z}t: teeth already touch at the root circle")
        # each fillet eats asin(rho/(rf+rho)) of it; leave a quarter of the gap as flat root
        usable = 0.375 * gap
        caps.append(self.rf * math.sin(usable) / max(1e-9, 1 - math.sin(usable)))

        rho = min(caps)
        if rho <= 1e-4:
            raise GearError(f"{self.z}t: no room for a root fillet (caps {caps})")
        return rho

    def fillet_arc(self, side, n=7):
        """Tangent arc blending the flank into the root circle. Returns points root -> flank.

        Two regimes, and they are genuinely different geometry:
          rf < rb   the flank below the base circle is a RADIAL line, and a radial line meets a
                    concentric circle at exactly 90 deg, so the fillet has a closed form.
          rf >= rb  there is no sub-base region at all; the involute runs right down to the root
                    and the tangency has to be solved for.
        The 23t output is the second kind (its root sits 0.126 above its base circle) and every
        other gear here is the first, so both paths are live in this build.
        """
        rho = self.root_fillet

        if self.rf < self.rb:
            d = math.asin(rho / (self.rf + rho))
            c_ang = side * (self.delta_b + d)
            centre = Vector((self.rf + rho) * math.cos(c_ang),
                            (self.rf + rho) * math.sin(c_ang), 0)
            r_line = math.sqrt((self.rf + rho) ** 2 - rho ** 2)
            p_flank = Vector(r_line * math.cos(side * self.delta_b),
                             r_line * math.sin(side * self.delta_b), 0)
            p_root = Vector(self.rf * math.cos(c_ang), self.rf * math.sin(c_ang), 0)
        else:
            r0 = min(self.rf + 3 * rho, 0.5 * (self.rf + self.ra))
            p0 = self.point(r0, side)
            t = self.tangent(r0, side)

            # Normal into the VOID: away from this tooth's centreline. Right flank (side = -1)
            # has its void at lower angle, left flank at higher, hence theta_hat * side.
            theta_hat = Vector(-p0.Y, p0.X, 0)
            theta_hat = theta_hat / theta_hat.length
            n1 = Vector(t.Y, -t.X, 0)
            normal = n1 if n1.dot(theta_hat * side) > 0 else Vector(-t.Y, t.X, 0)

            # |p0 + u*t + rho*normal| = rf + rho  ->  quadratic in u
            a_vec = p0 + normal * rho
            b = a_vec.dot(t)
            c = a_vec.length ** 2 - (self.rf + rho) ** 2
            disc = b * b - c
            if disc < 0:
                raise GearError(f"{self.z}t: root fillet has no tangent solution")
            # Two roots, and they are far apart: the near one is the tangency just below p0, the
            # far one is on the opposite side of the axis. Take the smallest non-negative.
            roots = sorted(r for r in (-b - math.sqrt(disc), -b + math.sqrt(disc)) if r >= 0)
            if not roots:
                raise GearError(f"{self.z}t: root fillet tangency fell below the root circle")
            u = roots[0]
            if u > (p0.length - self.rf) + rho:
                raise GearError(f"{self.z}t: root fillet tangency ran past the root circle "
                                f"(u={u:.3f} from r={p0.length:.3f})")
            centre = a_vec + t * u
            p_flank = p0 + t * u
            p_root = centre * (self.rf / centre.length)

        a0 = math.atan2((p_root - centre).Y, (p_root - centre).X)
        a1 = math.atan2((p_flank - centre).Y, (p_flank - centre).X)
        sweep = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi

        return [centre + Vector(math.cos(a0 + sweep * i / (n - 1)),
                                math.sin(a0 + sweep * i / (n - 1)), 0) * rho
                for i in range(n)]

    def flank_pts(self, side, n_inv):
        """The whole flank, root tangency up to the tip, as one monotonic-in-radius run."""
        pts = self.fillet_arc(side)
        lo = pts[-1].length

        # Case A leaves a straight radial run between the fillet and the base circle. Pin the
        # base-circle point explicitly so the spline cannot bow across the junction.
        if self.rb > lo + 1e-9:
            pts.append(self.point(self.rb, side))
            lo = self.rb

        # Bias the samples toward the base circle, which is where involute curvature lives.
        for i in range(1, n_inv):
            f = i / (n_inv - 1)
            pts.append(self.point(lo + (self.ra - lo) * (f ** 1.3), side))
        return pts


def _spin(pts, phi):
    """Rotate points about +Z. Done in arithmetic, not a Location: build123d's Rotation does
    not multiply a bare Vector, and at a few thousand points per gear this is also faster."""
    c, s = math.cos(phi), math.sin(phi)
    return [Vector(p.X * c - p.Y * s, p.X * s + p.Y * c, 0) for p in pts]


def _tooth_edges(fl, phi, n_involute):
    """Edges for one tooth centred at angle phi, plus the root arc leading into it."""
    right = _spin(fl.flank_pts(-1, n_involute), phi)
    left = _spin(list(reversed(fl.flank_pts(+1, n_involute))), phi)

    d_tip = fl.delta(fl.ra)
    tip = CenterArc((0, 0), fl.ra,
                    start_angle=math.degrees(phi - d_tip),
                    arc_size=math.degrees(2 * d_tip),
                    mode=Mode.PRIVATE)

    return right, left, tip


def gear_profile_edges(z, m, alpha, x, ra, rf, thinning, root_fillet, n_involute=18):
    """The closed 2D outline of the gear, as build123d edges on the XY plane."""
    fl = _Flank(z, m, alpha, x, ra, rf, thinning, root_fillet)
    edges = []
    roots = []          # (angle of the root-circle tangency) for each flank, in order

    for k in range(z):
        phi = 2 * math.pi * k / z
        right, left, tip = _tooth_edges(fl, phi, n_involute)
        edges += [Spline(*right), tip, Spline(*left)]
        roots.append((math.atan2(right[0].Y, right[0].X),
                      math.atan2(left[-1].Y, left[-1].X)))

    # Root arcs: from each tooth's left tangency round to the next tooth's right tangency.
    for k in range(z):
        a0 = roots[k][1]
        a1 = roots[(k + 1) % z][0]
        sweep = (a1 - a0) % (2 * math.pi)
        edges.append(CenterArc((0, 0), fl.rf, start_angle=math.degrees(a0),
                               arc_size=math.degrees(sweep), mode=Mode.PRIVATE))

    return edges, fl


# ===========================================================================================
# Solids
# ===========================================================================================

def gear_blank(z, m, alpha, x, ra, rf, thinning, root_fillet, n_involute=18):
    """The gear's 2D face, unextruded. Useful when a part wants to fuse it into something."""
    edges, fl = gear_profile_edges(z, m, alpha, x, ra, rf, thinning, root_fillet, n_involute)
    return make_face(edges, mode=Mode.PRIVATE), fl


def spur_gear(z, m, alpha, x, *, width, ra, rf, thinning=0.0, root_fillet=0.4,
              bore=None, n_involute=18, base_z=0.0):
    """A spur gear solid, axis +Z, sitting on base_z, tooth 1 centred on +X."""
    face, fl = gear_blank(z, m, alpha, x, ra, rf, thinning, root_fillet, n_involute)
    solid = extrude(face, amount=width)
    if bore:
        solid -= Cylinder(radius=bore / 2, height=width * 3,
                          rotation=(0, 0, 0)).locate(Location((0, 0, width / 2)))
    if base_z:
        solid = Pos(0, 0, base_z) * solid
    solid.label = f"{z}t_m{m}_x{x:+.4f}"
    return solid, fl


# ===========================================================================================
# Measurement · the self-check measures the SOLID, never the inputs
# ===========================================================================================

def gear_facts(solid, z_expected, r_ref, rf, ra, *, ring_t=0.02, probe_h=0.4):
    """Measure a finished gear solid. Everything here is read off the geometry.

    Tooth count and tooth thickness come from intersecting the gear with a hair-thin annulus
    at the reference circle: the intersection falls into exactly one lump per tooth, and its
    volume divided by (z * ring_t * probe_h) is the tooth thickness on that circle.
    """
    bb = solid.bounding_box()
    z0 = bb.min.Z

    def ring(r, t, h):
        outer = Cylinder(radius=r + t / 2, height=h)
        inner = Cylinder(radius=r - t / 2, height=h * 3)
        return Pos(0, 0, z0 + h / 2) * (outer - inner)

    probe = solid & ring(r_ref, ring_t, probe_h)
    lumps = probe.solids()
    vol = sum(s.volume for s in lumps)
    thickness = vol / (z_expected * ring_t * probe_h) if z_expected else float("nan")

    # Root: just outside it the teeth are separate lumps, just inside it the body is continuous.
    above = (solid & ring(rf + 0.05, ring_t, probe_h)).solids()
    below = (solid & ring(rf - 0.05, ring_t, probe_h)).solids()

    # Tip. NOT the bounding box: with an odd tooth count no two teeth are diametrically
    # opposed, so a bbox under-reads the tip circle by tens of microns and looks like a
    # geometry error when it is really a measurement error. Take the furthest point from the
    # axis instead, and bracket it with rings to prove nothing sticks out past it.
    tip_r = max(math.hypot(v.X, v.Y) for v in solid.vertices())
    inside = (solid & ring(ra - 0.02, ring_t, probe_h)).solids()
    outside = (solid & ring(ra + 0.02, ring_t, probe_h)).solids()

    return {
        "tip_d_measured": 2 * tip_r,
        "tip_d_bbox": max(bb.size.X, bb.size.Y),
        "tooth_count": len(lumps),
        "tooth_thickness_at_ref": thickness,
        "lumps_above_root": len(above),
        "lumps_below_root": len(below),
        "lumps_inside_tip": len(inside),
        "lumps_outside_tip": len(outside),
        "height": bb.size.Z,
        "volume": solid.volume,
    }


