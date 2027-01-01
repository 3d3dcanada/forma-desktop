"""PRINTABILITY · does this solid actually print, measured off its faces.

The rule every slicer uses: a downward-facing surface steeper than about 45 degrees from
vertical will droop without support. Written as a normal test, with n the outward unit normal
and d = -n.z,

    d = 0     vertical wall           fine
    d = 0.707 a 45 degree overhang    the limit
    d = 1     horizontal, facing down  needs support, or has to bridge

Two things this deliberately does NOT do, because pretending otherwise would be worse than
saying nothing:

  BRIDGING. A downward face spanning a short gap between two supported walls prints fine as a
  bridge; the top of a horizontal bore is the everyday case. Geometry alone cannot always tell a
  bridge from an island, so bores are reported SEPARATELY as bridges rather than silently
  counted as clean or silently failed. A cylindrical downward face narrower than `bridge_max`
  is called a bridge.

  BED CONTACT. Faces sitting on the build plate are support-free by definition, so anything
  within `bed_tol` of the lowest point is excluded.

The number that matters is unsupported ISLAND area. Anything above zero is a real decision.
"""

import math

__all__ = ["overhang_report", "bed_area", "check_part", "degenerate_faces",
           "step_roundtrip_delta", "stl_fidelity", "check_delivery", "precise_volume",
           "OVERHANG_LIMIT_DEG"]

OVERHANG_LIMIT_DEG = 45.0


def precise_volume(shape, eps=1e-6):
    """Volume by Gauss-Kronrod. USE THIS, not `.volume`, on anything spline-heavy.

    THREE WAYS TO ASK OCC FOR A VOLUME AND ONLY ONE OF THEM IS TRUSTWORTHY. Cross-checked
    against a very fine triangulation, which is an independent measurement:

                            .volume      VolumeProperties(Eps)   VolumePropertiesGK   fine mesh
        94 tooth wheel     90118.96            91615.74              91615.74          91544.24
        fluted post         6013.55             6237.78               6011.91           6010.80

    `.volume` is what build123d gives you, and it is 1.6 percent LOW on the wheel. The `Eps`
    overload of VolumeProperties, which looks like the careful choice and even hands back an
    achieved-error figure of 1.9e-11, is 3.7 percent HIGH on the post. Different shapes,
    different liar, and neither one warns. Only VolumePropertiesGK tracks the mesh on both.

    It matters because every check here is a volume: part masses, interference sweeps, round-trip
    deltas, the STL comparison.
    """
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumePropertiesGK_s(shape.wrapped, props, eps)
    return props.Mass()


# ===========================================================================================
# Does the FILE hold the part · the solid in memory is not the thing you ship
# ===========================================================================================

_boolean_note = """
THE SWEPT-SOLID TRAP · why a delivery check must build its parts FRESH
----------------------------------------------------------------------
A boolean does not leave its operands alone. In `a & b` the TOOL side, `b`, can come back with
extra faces bolted into the underlying TShape, and `Location * shape` hands out a moved copy
that SHARES that TShape with the original. So sweeping a part through an intersection test
quietly corrupts the part you still hold a reference to.

It does not corrupt the geometry. It corrupts the MEASUREMENT: OCC integrates over the extra
faces and the volume roughly doubles. Export it and the file is perfect, which is exactly what
makes this so hard to see.

Measured on a pinion rolled against a crown gear 52 times to prove that the mesh turns:

    fresh pinion()                 2028.076 mm3
    the same object after the sweep 4013.876 mm3      <- same Python object, 1 solid, 51 faces
    that object exported to STEP    2028.076 mm3      <- the file was right all along

The crown gear came through untouched because it was always the OBJECT side of `spun & placed` and
never the tool.

So: NEVER measure a solid for delivery after it has been a boolean operand. Build it again. It
costs a rebuild, and the check then measures the part.
"""


def step_roundtrip_delta(solid, tag="part"):
    """Volume the solid loses when written to STEP and read straight back. Should be 0.

    Not a formality. A solid can measure perfectly in memory and be corrupt on disk, and the
    delivered folder is the disk copy. A drum with pins came back 3.62 mm3 light this way: a
    sphere placed by translation keeps its seam meridian pointing at global +X, so a pin on the
    far side of the drum had the wall trimming a cap right across that seam, and the round-trip
    mis-resolved the face. Everything in memory said the part was fine. See gears._seam_note.
    """
    import os
    import tempfile

    from build123d import export_step, import_step

    d = tempfile.mkdtemp(prefix="mech-rt-")
    f = os.path.join(d, tag + ".step")
    export_step(solid, f)
    return precise_volume(solid) - precise_volume(import_step(f))


def stl_fidelity(path, solid=None):
    """Is the STL on disk a closed mesh, and is it the same object as `solid`?

    An STL is a triangulated approximation, so its volume is legitimately a little under the
    exact solid's on any curved part: the chords cut the corner. What is NOT legitimate is a
    mesh that is not watertight, or a volume that is out by more than the faceting can explain.
    Returns a dict; `watertight` is the one that decides whether a slicer can use it.

    MERGE THE VERTICES FIRST. An STL is a bag of loose triangles with every corner written out
    three times over, once per face that meets there. Loaded raw it has no shared edges at all,
    so trimesh reports it as unwatertight with one body PER TRIANGLE, and a file with 132116
    perfectly good facets reads as 132116 separate broken solids. That is a fact about the file
    format, not about the part.
    """
    import trimesh

    import collections

    m = trimesh.load(path, process=False, force="mesh")
    raw_faces = int(len(m.faces))
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())     # trimesh 4 spelling; the old remove_* is gone

    # Say WHY, not just that it failed. An edge used by ONE face is a hole; an edge used by
    # more than two is a non-manifold pinch, where two bits of surface touch along a line
    # instead of crossing. They are different defects with different causes: holes come from
    # sliver faces the mesher skipped, pinches come from a boolean that was exactly tangent.
    mult = collections.Counter(map(tuple, m.edges_sorted))
    open_edges = sum(1 for c in mult.values() if c == 1)
    pinched = sum(1 for c in mult.values() if c > 2)

    out = {
        "watertight": bool(m.is_watertight),
        "triangles": raw_faces,
        "degenerate": raw_faces - int(len(m.faces)),
        "open_edges": open_edges,
        "nonmanifold_edges": pinched,
        "volume": float(m.volume) if m.is_watertight else float("nan"),
        "bodies": int(m.body_count),
    }
    if solid is not None and out["watertight"]:
        # PRECISE volume, not `.volume`. Comparing a fine mesh against a coarsely integrated
        # solid reads as a 1.6 percent mesh error when the mesh is the accurate one.
        sv = precise_volume(solid)
        out["solid_volume"] = sv
        out["delta"] = sv - out["volume"]
        out["delta_pct"] = 100.0 * out["delta"] / sv if sv else 0.0
    return out


def step_tol(solid, *, rel=1e-7, floor=1e-6):
    """How much STEP round-trip error is numerical noise rather than a defect.

    A flat absolute tolerance is wrong at both ends. OCC integrates the volume of a spline-heavy
    solid to a relative accuracy, so an 11700 mm3 hobbed gear legitimately comes back
    0.0002 mm3 different and a 1e-6 absolute limit would fail it forever. Scale with the part
    and the noise stays noise, while the fault this check exists for stays enormous: that
    drum lost 3.62 mm3 on 1242 mm3, which is 29000 times this tolerance.
    """
    # PER SOLID. A print-in-place module is eight spline-heavy solids in one file, and each one
    # carries its own integration noise: one came back 0.0023 mm3 different on
    # 10761, which is 2.1e-7 and refused at 1e-7. The fault this exists for is still four
    # orders of magnitude away.
    n = max(1, len(solid.solids()))
    return max(floor, rel * abs(precise_volume(solid)) * n)


def check_delivery(name, solid, *, step_path=None, stl_path=None, mesh_tol_pct=1.0,
                   verbose=True):
    """The delivered files ARE the part. Round-trip the STEP, and mesh-check the STL.

    Returns (ok, report). `mesh_tol_pct` is how much volume the triangulation may legitimately
    lose to chord error before it stops being faceting and starts being a defect.
    """
    tol = step_tol(solid)
    r = {"step_delta": step_roundtrip_delta(solid, name), "step_tol": tol,
         "volume": precise_volume(solid)}
    ok = abs(r["step_delta"]) <= tol

    if step_path:
        from build123d import import_step
        _file = import_step(step_path)
        r["step_file_delta"] = precise_volume(solid) - precise_volume(_file)
        ok = ok and abs(r["step_file_delta"]) <= tol
        # AND THE AREA, because a volume cannot see a SHAPE change that keeps the volume. A
        # herringbone gear measures -0.0000 mm3 against the same SPUR gear: a
        # helical gear is the same section at every z, so the volumes are equal by construction
        # and the check said the old file was the new part. The flanks are 1/cos(beta) longer,
        # and the area sees that. 0.2 percent: round-tripped splines agree far inside it.
        _a0, _a1 = solid.area, _file.area
        r["step_file_area_pct"] = 100.0 * (_a0 - _a1) / _a0 if _a0 else 0.0
        ok = ok and abs(r["step_file_area_pct"]) <= 0.2
    if stl_path:
        r["stl"] = stl_fidelity(stl_path, solid)
        ok = ok and r["stl"]["watertight"] and r["stl"]["bodies"] == len(solid.solids())
        if r["stl"]["watertight"]:
            ok = ok and abs(r["stl"]["delta_pct"]) <= mesh_tol_pct

    if verbose:
        bits = [f"solid {r['volume']:.3f} mm3 in {len(solid.solids())}",
                f"step round-trip {r['step_delta']:+.4f} mm3"]
        if "step_file_delta" in r:
            bits.append(f"file {r['step_file_delta']:+.4f} mm3, area {r['step_file_area_pct']:+.3f} %")
        if "stl" in r:
            s = r["stl"]
            why = ""
            if not s["watertight"]:
                why = (f" ({s['open_edges']} holes, {s['nonmanifold_edges']} pinched edges)"
                       if s["open_edges"] or s["nonmanifold_edges"] else "")
            bits.append("STL " + ("watertight" if s["watertight"] else "NOT WATERTIGHT") + why
                        + f", {s['bodies']} body, {s['triangles']} tri"
                        + (f", {s['degenerate']} degenerate" if s["degenerate"] else "")
                        + (f", {s['delta_pct']:+.3f} %" if s["watertight"] else ""))
        print(f"[{'  ok  ' if ok else ' FAIL '}] {name:<14} " + "   ".join(bits))
    return ok, r


def degenerate_faces(solid, *, min_area=1e-6):
    """Faces too small to triangulate. Anything here means the exported STL has HOLES.

    A boolean whose edges land exactly on top of each other leaves OCC with sliver faces a few
    microns across. They are invisible in a render and harmless to a volume measurement, but the
    mesher skips them and the STL comes out unwatertight, which a slicer will either refuse or
    silently fill wrong. A cone whose bottom edge was coincident
    with a gear's root circle produced 20 of them.
    """
    return [f for f in solid.faces() if f.area < min_area]


def _sample_face(face, samples):
    """Normal and point at a grid of positions across the face.

    ONE normal per face is not enough and quietly gets the answer wrong. A sphere is a single
    face in OCC, so sampling its centre says "vertical wall, fine" while its entire lower half
    is unprintable. Every curved face has this problem, and a hobbed gear tooth is nothing but
    curved faces. So sample, and weight by area.
    """
    out = []
    for i in range(samples):
        for j in range(samples):
            u = (i + 0.5) / samples
            v = (j + 0.5) / samples
            try:
                p = face.position_at(u, v)
                n = face.normal_at(p)
            except Exception:
                continue
            out.append((p, n))
    return out


def bed_area(solid, *, bed_tol=0.05, samples=5):
    """Area actually touching the build plate. Small here means it pops off mid-print."""
    z0 = solid.bounding_box().min.Z
    total = 0.0
    for f in solid.faces():
        pts = _sample_face(f, samples)
        if not pts:
            continue
        hits = sum(1 for p, n in pts if n.Z < -0.9 and p.Z <= z0 + bed_tol)
        total += f.area * hits / len(pts)
    return total


def overhang_report(solid, *, limit_deg=OVERHANG_LIMIT_DEG, bed_tol=0.05,
                    min_area=0.20, bridge_max=6.0, bump_max=2.0, flat_down_deg=35.0,
                    samples=5, pip_gap=None):
    """Downward-facing area worse than the limit, split into bridges and islands.

    Area is apportioned by SAMPLE, not by face, so a face that is half fine and half overhanging
    contributes half its area. The bed exclusion is also per sample: excluding a whole face
    because its bounding box touched the plate exempted an entire sphere.
    """
    z0 = solid.bounding_box().min.Z
    d_limit = math.cos(math.radians(limit_deg))

    # PRINT IN PLACE. A flat face pointing straight down is the one thing that cannot
    # print in mid air -- unless it is ONE LAYER above solid of the same print, which is the
    # whole trick of a print-in-place mechanism: the slicer lays that first layer onto the part
    # below, it sticks a little, and a twist breaks it free. `pip_gap` is that layer (0.20). A
    # downward face is supported when EVERY sample of it has solid within pip_gap + 0.1 below.
    _pip_solids = list(solid.solids()) if pip_gap else []

    def _pip_supported(over, face):
        if not pip_gap:
            return False
        # ON THE FACE ONLY: `position_at(u, v)` samples the face's parametric box, and on an
        # annulus with windows some of those land in the holes, over nothing.
        on = []
        for p, _n in over:
            try:
                if not face.is_inside(p):
                    continue
            except Exception:
                pass
            on.append(p)
        if not on:
            return False
        # NINETY PERCENT, not all: a 2.6 mm dowel hole under a gear's footprint is bridged by the
        # gear's first layer without comment, and one sample over it must not condemn the face.
        # What it must not be is a gear hanging over nothing: the unsupported fraction is capped
        # and so is its absolute area.
        sup = 0
        for p in on:
            q = (p.X, p.Y, p.Z - pip_gap - 0.10)
            if any(sl.is_inside(q) for sl in _pip_solids):
                sup += 1
        frac_sup = sup / len(on)
        unsupported_area = face.area * (1.0 - frac_sup)
        return frac_sup >= 0.90 and unsupported_area <= 15.0

    islands, bridges, bumps, pip = [], [], [], []
    for f in solid.faces():
        if f.area < min_area:
            continue
        pts = _sample_face(f, samples)
        if not pts:
            continue

        over = [(p, n) for p, n in pts if -n.Z > d_limit and p.Z > z0 + bed_tol]
        if not over:
            continue

        frac = len(over) / len(pts)
        area = f.area * frac
        if area < min_area:
            continue

        bb = f.bounding_box()
        # Bridging is about how far the plastic must REACH HORIZONTALLY over nothing, so the
        # span that matters is the NARROWER horizontal dimension. Using the wider one called
        # every cross hole an island: a 1.95 mm bore through a 12 mm post measured 12 mm across
        # (its length) rather than 1.95 (its diameter).
        span = min(bb.size.X, bb.size.Y)
        worst = max(-n.Z for _p, n in over)
        entry = {
            "area": area,
            "z": min(p.Z for p, _n in over),
            # angle from STRAIGHT DOWN. 0 deg is a flat downward face (worst), 90 is a
            # vertical wall (fine). It is not the angle from vertical.
            "angle_from_down_deg": math.degrees(math.acos(min(1.0, worst))),
            "span": span,
            "frac": frac,
            "geom": str(f.geom_type),
        }
        # A BUMP is an overhang whose unsupported horizontal reach is under bump_max. Every
        # fillet, chamfer and surface detail is one. A 1.2 mm sphere standing off a wall
        # overhangs by 0.6 mm, which prints without comment; calling that an island would
        # condemn every rounded feature ever drawn. Judged on REACH, not on angle.
        #
        # EXCEPT WHEN IT IS FLAT. Judging on reach ALONE let a flat face pointing straight at the
        # bed pass as surface detail, and a flat face in mid air is the one thing that cannot
        # print at any size -- there is nothing to bridge between and nothing to climb from, so
        # it droops. A sloped or sharp underside prints, a flat one in mid air does not.
        #
        # The discriminator is PLANE plus near-zero angle, and it has to be both. A fillet's
        # lowest sample also reads 0 deg from down -- that is its tangent point -- but a fillet
        # is not planar, so it stays a bump and every rounded feature drawn is still safe.
        _flat_in_air = ("PLANE" in str(f.geom_type).upper()
                        and entry["angle_from_down_deg"] < flat_down_deg)
        if span <= bump_max and not _flat_in_air:
            bumps.append(entry)
        elif "CYLINDER" in str(f.geom_type).upper() and span <= bridge_max:
            bridges.append(entry)
        elif _pip_supported(over, f):
            pip.append(entry)
        else:
            islands.append(entry)

    islands.sort(key=lambda e: -e["area"])
    bridges.sort(key=lambda e: -e["area"])
    bumps.sort(key=lambda e: -e["area"])
    return {
        "island_area": sum(e["area"] for e in islands),
        "bridge_area": sum(e["area"] for e in bridges),
        "bump_area": sum(e["area"] for e in bumps),
        "islands": islands,
        "bridges": bridges,
        "bumps": bumps,
        "pip_area": sum(e["area"] for e in pip),
        "pip": pip,
        "bed_area": bed_area(solid, bed_tol=bed_tol, samples=samples),
    }


def check_part(name, solid, *, limit_deg=OVERHANG_LIMIT_DEG, island_tol=1.0, verbose=True,
               pip_gap=None):
    """Report one part. Returns True when it prints support-free AND meshes watertight.
    `pip_gap`: this part prints in place; a flat down face one layer over its own solid is fine."""
    r = overhang_report(solid, limit_deg=limit_deg, pip_gap=pip_gap)
    bb = solid.bounding_box()
    degen = degenerate_faces(solid)
    r["degenerate"] = len(degen)
    ok = r["island_area"] <= island_tol and not degen
    if verbose:
        flag = "  ok  " if ok else " SUPP "
        print(f"[{flag}] {name:<14} bed {r['bed_area']:7.1f} mm2   "
              f"islands {r['island_area']:7.2f} mm2   bridges {r['bridge_area']:6.2f}   "
              f"bumps {r['bump_area']:6.2f} mm2   h {bb.size.Z:5.2f}"
              + (f"   pip {r['pip_area']:7.2f} mm2 on one layer" if r.get("pip_area") else "")
              + (f"   DEGENERATE x{r['degenerate']}" if r["degenerate"] else ""))
        for e in r["islands"][:4]:
            print(f"           island {e['area']:7.2f} mm2 at z {e['z']:6.2f}  "
                  f"{e['angle_from_down_deg']:5.1f} deg from straight down  "
                  f"reach {e['span']:.2f} mm  {e['geom']}")
    return ok, r


# ===========================================================================================
# Self-check · the checker must FAIL bad geometry, or it is decoration
# ===========================================================================================

def _self_check():
    from build123d import Box, Cone, Cylinder, Pos, Rot, Sphere

    fails = []

    def expect(should_pass, name, solid, note=""):
        ok, r = check_part(name, solid, verbose=False)
        good = (ok == should_pass)
        want = "support-free" if should_pass else "NEEDS SUPPORT"
        print(f"[{'  ok  ' if good else ' FAIL '}] {name:<26} expected {want:<13} "
              f"islands {r['island_area']:7.2f} mm2  bridges {r['bridge_area']:6.2f}"
              + (f"   {note}" if note else ""))
        if not good:
            fails.append(name)

    print("PRINTABILITY self-check")
    print()

    # Things that must PASS.
    expect(True, "cube", Pos(0, 0, 10) * Box(20, 20, 20))
    # 10 wide over 20 tall is only 26.6 deg from vertical, well inside the 45 limit.
    expect(True, "cone, point up", Pos(0, 0, 10) * Cone(bottom_radius=10, top_radius=0, height=20))
    expect(True, "cylinder standing", Pos(0, 0, 10) * Cylinder(radius=6, height=20))
    # A 1.95 bore through a 12 post: the everyday bridge, and the case that broke the first
    # version of the span metric.
    post = Pos(0, 0, 20) * Cylinder(radius=6, height=40)
    post -= Pos(0, 0, 20) * Cylinder(radius=0.975, height=40).rotate(
        __import__("build123d").Axis.Y, 90)
    expect(True, "post with cross bore", post, "must read as a bridge, not an island")

    # Things that must FAIL.
    tee = (Pos(0, 0, 10) * Cylinder(radius=4, height=20)) + (Pos(0, 0, 22) * Box(40, 40, 4))
    expect(False, "T: plate on a post", tee, "the classic unsupported island")
    # A shallow inverted cone is NOT a failure: 10 wide over 20 tall is 26.6 deg from vertical
    # and prints fine. My first version of this test expected it to fail, which was wrong about
    # the physics, not about the checker. Make it genuinely shallow instead: 20 wide over 6 tall
    # is 73 deg from vertical and will absolutely droop.
    expect(True, "inverted cone, steep walls",
           Pos(0, 0, 10) * Cone(bottom_radius=0, top_radius=10, height=20),
           "26.6 deg from vertical, printable")
    expect(False, "inverted cone, shallow walls",
           Pos(0, 0, 3) * Cone(bottom_radius=0, top_radius=20, height=6),
           "73 deg from vertical, droops")
    expect(False, "sphere", Pos(0, 0, 10) * Sphere(radius=10))
    mush = (Pos(0, 0, 10) * Cylinder(radius=3, height=20)) + (Pos(0, 0, 22) * Cylinder(
        radius=14, height=4))
    expect(False, "mushroom", mush)

    # --- the volume itself has to be trustworthy ---------------------------------------------
    # NEGATIVE CONTROL: on a spline-heavy solid, `.volume` and `precise_volume` MUST disagree.
    # If they ever stop disagreeing, OCC has changed its default and the helper can be retired.
    # Until then, a green here would mean this check has gone blind to a 1.6 percent error in
    # the one number every other check in this project is built on.
    # The decisive form of this control is not "two numbers disagree" but "WHICH one is right".
    # A fine triangulation is an independent third measurement, so let it break the tie between
    # all three of OCC's answers. This is the control that would have caught the first version
    # of `precise_volume`, which used the Eps overload of VolumeProperties and was 3.7 percent
    # HIGH on one shape while looking perfectly convincing on another.
    import os as _os
    import tempfile as _tf

    from build123d import export_stl as _export_stl
    from OCP.BRepGProp import BRepGProp as _BG
    from OCP.GProp import GProp_GProps as _GP

    from .gears import helical_gear
    spline, _ = helical_gear(40, 1.0, math.radians(20), 0.0, width=20.0, ra=21.0, rf=18.0,
                             beta_deg=35.0, root_fillet=0.3)
    _p = _GP()
    _BG.VolumeProperties_s(spline.wrapped, _p, 1e-4)
    v_eps, v_default, v_gk = _p.Mass(), spline.volume, precise_volume(spline)
    _f = _os.path.join(_tf.mkdtemp(prefix="mech-vol-"), "spline.stl")
    _export_stl(spline, _f, tolerance=0.002, angular_tolerance=0.05)
    meshed = stl_fidelity(_f)["volume"]
    off = {"GK": abs(meshed - v_gk), ".volume": abs(meshed - v_default),
           "Eps": abs(meshed - v_eps)}
    # Do NOT demand that GK be the strict winner here. On THIS gear the Eps overload happens to
    # agree with it; on a fluted post Eps goes 3.7 percent wrong. One control gear
    # cannot show both failures, so ask only what it can prove: GK tracks the mesh, and the
    # answer build123d hands you as `.volume` does not.
    good = off["GK"] < 0.3 * off[".volume"] and off["GK"] / meshed < 0.002
    print(f"[{'  ok  ' if good else ' FAIL '}] {'GK is the volume to trust':<26} "
          f"mesh says {meshed:9.2f}:   GK {off['GK']:.2f} off, "
          f".volume {off['.volume']:.2f}, Eps {off['Eps']:.2f}")
    if not good:
        fails.append("GK is the volume to trust")
    # And it must agree on something prismatic, or the helper is the broken one.
    box = Box(20, 30, 40)
    good = abs(precise_volume(box) - 24000.0) < 1e-6 and abs(box.volume - 24000.0) < 1e-6
    print(f"[{'  ok  ' if good else ' FAIL '}] {'both agree on a plain box':<26} "
          f"expected 24000        {box.volume:.4f} and {precise_volume(box):.4f}")
    if not good:
        fails.append("both agree on a plain box")

    # --- file fidelity ----------------------------------------------------------------------
    print()
    d = step_roundtrip_delta(Pos(0, 0, 10) * Cylinder(radius=6, height=20), "plain")
    good = abs(d) < 1e-6
    print(f"[{'  ok  ' if good else ' FAIL '}] {'STEP round-trip, plain solid':<26} "
          f"expected exact        delta {d:.6f} mm3")
    if not good:
        fails.append("STEP round-trip, plain solid")

    # NEGATIVE CONTROL. A sphere placed by TRANSLATION onto the far side of a cylinder puts its
    # seam inside the cap the wall trims away, and the round-trip eats material. This must stay
    # broken: if it ever reads zero, OCC has been fixed and the Rot placement rule in
    # gears.pin_drum can be retired. Until then, a green here means the check has gone blind.
    seam = Cylinder(radius=7.5, height=2.6) + Pos(-7.9, 0, 0) * Sphere(radius=0.6)
    seam += Pos(7.9 * math.cos(math.radians(150)), 7.9 * math.sin(math.radians(150)), 0) \
        * Sphere(radius=0.6)
    d_bad = step_roundtrip_delta(seam, "seam")
    good = abs(d_bad) > 1e-3
    print(f"[{'  ok  ' if good else ' FAIL '}] {'seam-in-the-cut STILL corrupts':<26} "
          f"expected a LOSS       delta {d_bad:.4f} mm3")
    if not good:
        fails.append("seam-in-the-cut STILL corrupts")

    # STL fidelity, both ways round. A sound export must read watertight, and a file with a
    # facet knocked out of it must NOT: an STL is loose triangles, so a checker that forgets to
    # merge coincident vertices calls every good file broken and can never tell the two apart.
    import os
    import struct
    import tempfile

    from build123d import export_stl

    tmp = tempfile.mkdtemp(prefix="mech-stl-")
    ball = Pos(0, 0, 10) * Cylinder(radius=6, height=20)
    whole = os.path.join(tmp, "whole.stl")
    export_stl(ball, whole)
    r = stl_fidelity(whole, ball)
    good = r["watertight"] and r["bodies"] == 1 and abs(r["delta_pct"]) < 1.0
    print(f"[{'  ok  ' if good else ' FAIL '}] {'STL export reads watertight':<26} "
          f"expected watertight   {r['bodies']} body, {r['triangles']} tri, "
          f"{r['delta_pct']:+.3f} % vs the solid")
    if not good:
        fails.append("STL export reads watertight")

    # NEGATIVE CONTROL: same mesh with the last facet removed, which is exactly what the
    # degenerate-face fault does. Binary STL is an 84 byte header ending in a
    # facet count, then 50 bytes per facet, so dropping one is a two line edit.
    holed = os.path.join(tmp, "holed.stl")
    with open(whole, "rb") as fh:
        blob = fh.read()
    n = struct.unpack("<I", blob[80:84])[0]
    with open(holed, "wb") as fh:
        fh.write(blob[:80] + struct.pack("<I", n - 1) + blob[84:84 + 50 * (n - 1)])
    r = stl_fidelity(holed, ball)
    good = not r["watertight"] and r["open_edges"] > 0
    print(f"[{'  ok  ' if good else ' FAIL '}] {'a holed STL is REJECTED':<26} "
          f"expected a hole       {n} facets minus 1 reads "
          f"{'watertight' if r['watertight'] else 'NOT watertight'}, "
          f"{r['open_edges']} open edges")
    if not good:
        fails.append("a holed STL is REJECTED")

    # NEGATIVE CONTROL: a boolean that is EXACTLY TANGENT to the surface it stops at. This
    # leaves no hole and no sliver, so `degenerate_faces` sees nothing wrong and the solid
    # measures perfectly; the mesher puts four triangles on the tangency line instead of two
    # and the STL stops being a closed volume. It happens when a
    # grip scallop's radius is exactly the grip's radius minus the rim's, so that it bottoms out on
    # the rim wall.
    rim = Pos(0, 0, 1.5) * (Cylinder(radius=33.0, height=3.0)
                            - Cylinder(radius=31.5, height=9.0))
    cuts = None
    for k in range(12):
        c = Rot(Z=360.0 * k / 12) * Pos(33.0, 0, 1.5) * Cylinder(radius=1.5, height=9.0)
        cuts = c if cuts is None else cuts + c
    tangent = rim - cuts
    tan_path = os.path.join(tmp, "tangent.stl")
    export_stl(tangent, tan_path)
    r = stl_fidelity(tan_path, tangent)
    good = not r["watertight"] and r["nonmanifold_edges"] > 0 and not degenerate_faces(tangent)
    print(f"[{'  ok  ' if good else ' FAIL '}] {'a TANGENT cut is REJECTED':<26} "
          f"expected pinched      {r['nonmanifold_edges']} non-manifold edges, "
          f"{len(degenerate_faces(tangent))} sliver faces on the solid")
    if not good:
        fails.append("a TANGENT cut is REJECTED")

    print()
    if fails:
        print(f"PRINTABILITY SELF-CHECK FAILED · {len(fails)}:")
        for f in fails:
            print(f"    - {f}")
        return 1
    print("PRINTABILITY SELF-CHECK PASSED")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_self_check())
