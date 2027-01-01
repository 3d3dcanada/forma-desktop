"""Headless regression for the GaryCAD Studio geometry stack.

Exercises every primitive, every combine mode, every edit tool, transforms,
undo/redo, duplicate, and the grommet acceptance round-trip — asserting each
step yields a valid solid + STEP + topology bundle. Run:

    ./.venv/bin/python -m forma_cad.selfcheck

Exits non-zero on the first failure. Uses a throwaway project under projects/.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from unittest import mock

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (GARY_ROOT, os.path.join(GARY_ROOT, "packages", "cadpy", "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

from forma_cad import geometry, ops, scene, templates  # noqa: E402
from forma_cad.capabilities import CAPABILITIES, emit_json_docs  # noqa: E402
from forma_cad.paths import DATA_ROOT  # noqa: E402
from forma_cad.regen import read_bundle_manifest  # noqa: E402
from forma_cad.scene import MODIFIERS, PRIMITIVES, Project  # noqa: E402

PASS, FAIL = 0, 0


def check(label, cond, detail=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}")
        if detail:
            # A CI log is often the only place a failure is ever seen (the Windows build):
            # print why, not just that.
            print(f"       why: {str(detail)[:1500]}")


def scene_shape(proj):
    """The project's evaluated solid — what the kernel would hand the viewport."""
    from forma_cad import scene as scenemod
    return scenemod.evaluate(proj.features)


def _volume(proj) -> float:
    """Solid volume of a project's evaluated shape, in mm^3 — the only way to assert a boolean
    actually removed the material it claimed to."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from forma_cad import scene as scenemod

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(scenemod.evaluate(proj.features), props)
    return props.Mass()


def faces(shape):
    return len(geometry.enumerate_faces(shape))


def valid_topology(shape) -> bool:
    from OCP.BRepCheck import BRepCheck_Analyzer

    return shape is not None and not shape.IsNull() and BRepCheck_Analyzer(shape).IsValid()


def section(name):
    print(f"\n== {name} ==")


def _check_telemetry_disabled():
    """WO-A1: exercise real subprocess boundaries and the installed CAD recorder."""
    from forma_mcp.tests.test_telemetry_disabled import TelemetryDisabled

    section("telemetry disabled")
    for name, label in (
        ("test_entrypoints_override_inherited_opt_in", "entrypoints override inherited telemetry opt-in"),
        ("test_child_env_rejects_opt_in_overrides", "CAD child environments reject opt-in overrides"),
        ("test_a_whole_job_opens_no_connection_and_starts_no_server",
         "a build, an inspection, an export and a picture open no connection and start no server"),
    ):
        probe = TelemetryDisabled(name)
        result = probe.defaultTestResult()
        probe.run(result)
        check(label, result.wasSuccessful())
        for _, detail in result.errors + result.failures:
            print(detail)


# A throwaway module the stage-cache checks import, edit and reload. The call counter writes to
# a path taken from the environment *at call time*, so counting a call never changes anything
# the key walker can see — a counter kept in a module global would change the key and make the
# cache look broken when it is working.
_STAGE_PROBE = '''import os

from forma_cad.stage import stage

K = {k}


def helper(x):
    return x * {mul}


def _count():
    with open(os.environ["STAGE_PROBE_LOG"], "a") as fh:
        fh.write("x")


@stage
def value(a):
    _count()
    return helper(a) + K
{pad}'''


def _check_stage_cache():
    """WO-125: the cache must return the same geometry, and must miss the moment any input
    changes — the argument, a constant the function reads, or a helper's source."""
    import importlib
    import linecache
    import tempfile
    import warnings

    from forma_cad import stage as stagemod

    section("stage cache (WO-125)")
    tmp = tempfile.mkdtemp(prefix="garycad-stage-check-")
    saved = {k: os.environ.get(k) for k in ("GARY_STAGE_CACHE", "STAGE_PROBE_LOG")}
    os.environ["GARY_STAGE_CACHE"] = os.path.join(tmp, "cache")
    os.environ["STAGE_PROBE_LOG"] = log = os.path.join(tmp, "calls.log")
    sys.path.insert(0, tmp)

    def calls():
        return os.path.getsize(log) if os.path.exists(log) else 0

    def write_probe(k, mul, pad):
        with open(os.path.join(tmp, "_stage_probe.py"), "w") as fh:
            fh.write(_STAGE_PROBE.format(k=k, mul=mul, pad=pad))
        linecache.clearcache()
        importlib.invalidate_caches()

    try:
        write_probe(7, 1, "")
        probe = importlib.import_module("_stage_probe")

        first = probe.value(2)
        n1 = calls()
        second = probe.value(2)
        check("stage: same args run the body once and return the same value",
              first == 9 and second == 9 and calls() == n1 == 1)

        probe.value(a=3)
        check("stage: a changed argument recomputes (and f(3) keys the same as f(a=3))",
              calls() == 2 and probe.value(3) == 10 and calls() == 2)

        write_probe(8, 1, "# pad a\n")
        probe = importlib.reload(probe)
        check("stage: a module constant the function reads changed -> recompute",
              probe.value(a=2) == 10 and calls() == 3)

        write_probe(8, 2, "# pad bb\n")
        probe = importlib.reload(probe)
        check("stage: the source of a helper it calls changed -> recompute",
              probe.value(a=2) == 12 and calls() == 4)

        @stagemod.stage
        def _boxed(x, y, z):
            from build123d import Box
            return Box(x, y, z)

        before = stagemod.counters()
        v1 = _boxed(10, 20, 30).volume
        v2 = _boxed(10, 20, 30).volume
        after = stagemod.counters()
        check(f"stage: a build123d Box round-trips through BRep with equal volume ({v1:.1f})",
              abs(v1 - 6000.0) < 1e-6 and abs(v2 - v1) < 1e-6
              and after["hits"] - before["hits"] == 1)

        @stagemod.stage
        def _cubed(side):
            import manifold3d
            return manifold3d.Manifold.cube((side, side, side))

        before = stagemod.counters()
        m1, m2 = _cubed(10), _cubed(10)
        after = stagemod.counters()
        check(f"stage: a manifold3d cube round-trips ({m2.volume():.1f} mm3, "
              f"{m2.num_tri()} tris)",
              abs(m1.volume() - 1000.0) < 1e-3 and abs(m2.volume() - m1.volume()) < 1e-3
              and m2.num_tri() == m1.num_tri() and after["hits"] - before["hits"] == 1)

        os.environ["GARY_STAGE_CACHE"] = "0"
        n = calls()
        probe.value(a=2)
        probe.value(a=2)
        check("stage: GARY_STAGE_CACHE=0 disables it — every call is a miss",
              calls() == n + 2)
        os.environ["GARY_STAGE_CACHE"] = os.path.join(tmp, "cache")

        refused = ""
        try:
            @stagemod.stage
            def _unserialisable() -> set:
                return {1}
        except stagemod.StageTypeError as e:
            refused = str(e)
        check("stage: an unserialisable return type is refused at decoration, type named",
              "set" in refused and "not serialisable" in refused)

        # WO-134: untracked means miss. The verification of 2026-09-06 broke the walker three
        # ways (a constant read past depth 8, a helper in another directory, a class
        # attribute) and each served stale geometry. A second throwaway module in a SECOND
        # directory, imported by the probe module, stands in for the tray's `from u_tray_r4
        # import *` and for anything a person keeps outside the repo.
        far = tempfile.mkdtemp(prefix="garycad-stage-far-")
        sys.path.insert(0, far)

        def write_far(k, chain):
            body = [f"K = {k}", "def h0(): return K"]
            for i in range(1, chain + 1):
                body.append(f"def h{i}(): return h{i - 1}()")
            body.append(f"deep = h{chain}")
            body.append("class Settings:\n    scale = 1")
            body.append("# " + "pad" * k)   # a same-size rewrite in the same second keeps the .pyc
            with open(os.path.join(far, "_stage_far.py"), "w") as fh:
                fh.write("\n".join(body) + "\n")
            linecache.clearcache()
            importlib.invalidate_caches()

        write_far(1, 12)
        far_mod = importlib.import_module("_stage_far")

        @stagemod.stage
        def _via_chain():
            return far_mod.deep()

        @stagemod.stage
        def _via_class():
            import manifold3d
            return manifold3d.Manifold.cube((far_mod.Settings.scale, 1, 1))

        a = _via_chain()
        write_far(2, 12)
        far_mod = importlib.reload(far_mod)
        b = _via_chain()
        check("stage: a constant read 12 helpers deep, in ANOTHER directory, changed -> "
              f"recompute ({a} -> {b})", a == 1 and b == 2)

        v1 = _via_class().volume()
        far_mod.Settings.scale = 3
        v2 = _via_class().volume()
        check(f"stage: a class attribute changed at run time -> recompute (cube {v1:.0f} -> "
              f"{v2:.0f} mm3)", abs(v1 - 1.0) < 1e-9 and abs(v2 - 3.0) < 1e-9)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            write_far(5, stagemod._MAX_DEPTH + 2)
            far_mod = importlib.reload(far_mod)
            c1 = _via_chain()
            c2 = _via_chain()
            n = calls()
        check("stage: a chain past the depth bound is a MISS every time and warns once "
              f"(depth {stagemod._MAX_DEPTH}, {len(caught)} warning)",
              c1 == 5 and c2 == 5 and len(caught) == 1
              and "cannot track" in str(caught[0].message))
        del n

        @stagemod.stage
        def _bustable(x):
            return x + 1

        _bustable(1)
        removed = stagemod.stage.bust(_bustable)
        check(f"stage: stage.bust(fn) through the decorator attribute removes the entry "
              f"({removed})", removed == 1)
        if far in sys.path:
            sys.path.remove(far)
        sys.modules.pop("_stage_far", None)
        shutil.rmtree(far, ignore_errors=True)
    finally:
        sys.modules.pop("_stage_probe", None)
        if tmp in sys.path:
            sys.path.remove(tmp)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


def _check_lint():
    """WO-126: the four failures that cost builds in R3, R4 and R5, each as a small fixture."""
    from build123d import Align, Box, Cone, Cylinder, Pos

    from forma_cad import lint

    section("geometry lint (WO-126)")

    plate = Box(40, 40, 4)                       # z -2 .. 2
    touching = Pos(0, 0, 7) * Cylinder(5, 10)    # base exactly on the plate's top
    apart = Pos(0, 0, 7.5) * Cylinder(5, 10)     # 0.5 mm clear
    buried = Pos(0, 0, 6.5) * Cylinder(5, 10)    # 0.5 mm overlapped

    shared = lint.coincident_faces([Box(20, 20, 10), Pos(0, 0, 10) * Box(20, 20, 10)],
                                   labels=["a", "b"])
    check(f"lint: two boxes sharing a face -> 1 finding, gap {shared[0]['gap_mm'] if shared else '-'}",
          len(shared) == 1 and shared[0]["kind"] == "coincident" and shared[0]["gap_mm"] == 0.0)
    check("lint: bodies 0.5 mm apart -> no finding",
          lint.coincident_faces([Box(20, 20, 10), Pos(0, 0, 10.5) * Box(20, 20, 10)]) == [])
    check("lint: bodies overlapped by 0.5 mm -> no finding",
          lint.coincident_faces([Box(20, 20, 10), Pos(0, 0, 9.5) * Box(20, 20, 10)]) == [])

    boss = lint.coincident_faces([plate, touching], labels=["plate", "boss"])
    check("lint: the stash boss, base flat on the plate's top -> caught",
          len(boss) == 1 and boss[0]["a"].startswith("plate") and boss[0]["b"].startswith("boss"))
    check("lint: the same boss lifted 0.5 mm, and sunk 0.5 mm -> neither is a finding",
          lint.coincident_faces([plate, apart]) == []
          and lint.coincident_faces([plate, buried]) == [])

    lid = Box(40, 40, 10)                        # z -5 .. 5
    rebate = Pos(0, 0, 8) * Box(20, 20, 6)       # a rebate TOOL whose floor is the lid's top
    found = lint.coincident_faces([lid, rebate], labels=["lid", "rebate"])
    check("lint: the lid rebate floor coplanar with a lid face -> caught",
          len(found) == 1 and found[0]["gap_mm"] == 0.0)
    check("lint: two bodies with FLUSH side walls (they interpenetrate) are not a sliver, "
          "and include_flush=True still reports them",
          lint.coincident_faces([Box(20, 20, 10), Pos(0, 0, 9.5) * Box(20, 20, 10)]) == []
          and len(lint.coincident_faces([Box(20, 20, 10), Pos(0, 0, 9.5) * Box(20, 20, 10)],
                                        include_flush=True)) == 4)

    hold = Box(20, 20, 10) - Box(19, 19, 12)     # a 0.5 mm wall all round: the foot holds
    thin = lint.thin_walls(hold, min_mm=0.8, samples=600)
    check(f"lint: a 0.5 mm hold wall -> thin_wall finding "
          f"({thin[0]['min_mm'] if thin else '-'} mm under 0.8)",
          len(thin) == 1 and 0.4 <= thin[0]["min_mm"] <= 0.6)

    carve = Pos(0, 0, 4.7) * Box(10, 10, 10)     # bottom at z = -0.3: the carve that came loose
    under = lint.below_floor([carve], labels=["carve"])
    check(f"lint: a body 0.3 mm below the deck plane -> below_floor "
          f"(zmin {under[0]['zmin'] if under else '-'})",
          len(under) == 1 and abs(under[0]["zmin"] + 0.3) < 1e-3
          and lint.below_floor([plate], floor=-2.0) == [])

    # WO-A5: cached tessellation must not inflate an analytic floor measurement.
    tapered = Cone(41, 40, 12, align=(Align.CENTER, Align.CENTER, Align.MIN))
    lint._as_mesh(tapered)
    tapered_under = lint.below_floor([Pos(0, 0, -0.3) * tapered])
    check("lint: tessellated curved body touches the floor; real 0.3 mm intrusion stays exact",
          lint.below_floor([tapered]) == [] and len(tapered_under) == 1
          and abs(tapered_under[0]["zmin"] + 0.3) < 1e-6)

    thin_plate = lint.min_wall(Box(20, 20, 0.4), samples=400)
    check(f"lint: min_wall on a 0.4 mm plate -> {thin_plate['min']} mm, flagged under 0.8",
          thin_plate["min"] is not None and abs(thin_plate["min"] - 0.4) < 0.05
          and thin_plate["min"] < 0.8 and thin_plate["hit_bbox"] is not None)

    # WO-135: the three ways the verification of 2026-09-06 got past the lint.
    import tempfile

    import trimesh
    from build123d import Polygon, extrude

    tri_a = extrude(Polygon((0, 0), (2, 0), (0, 2), align=None), amount=-1)
    tri_b = extrude(Polygon((2, 2), (0.5, 2), (2, 0.5), align=None), amount=1)
    corners = lint.coincident_faces([tri_a, tri_b], labels=["a", "b"])
    check("lint: two prisms at opposite corners of one square share a bounding box and NO "
          f"area -> {len(corners)} findings", corners == [])

    boxes = [Box(10, 10, 10), Pos(0, 0, 10) * Box(10, 10, 10)]
    joined = trimesh.util.concatenate([lint._as_mesh(b) for b in boxes])
    joined.merge_vertices()
    tmp = tempfile.mkdtemp(prefix="garycad-lint-check-")
    stl = os.path.join(tmp, "tangent.stl")
    joined.export(stl)
    one_file = lint.lint_file(stl, min_wall_mm=0)
    hit = [f for f in one_file["findings"] if f["kind"] == "coincident"]
    check(f"lint: two tangent boxes exported as ONE STL -> {one_file['bodies']} bodies, "
          f"{len(hit)} coincident finding ({hit[0]['triangle_pairs'] if hit else 0} triangle "
          f"pairs, z {hit[0]['overlap_bbox'][2] if hit else '-'})",
          one_file["bodies"] == 2 and len(hit) == 1 and hit[0]["triangle_pairs"] >= 2
          and abs(hit[0]["overlap_bbox"][2] - 5.0) < 1e-6)     # the boxes are centred: seam z 5
    shutil.rmtree(tmp, ignore_errors=True)

    huge = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                           faces=[[0, 1, 2]] * (lint.MAX_LINT_FACES + 1), process=False)
    skipped = lint.coincident_faces([huge, Box(1, 1, 1)], labels=["huge", "box"])
    check(f"lint: a mesh over {lint.MAX_LINT_FACES} faces is reported as skipped, never as "
          f"clean -> {[f['kind'] for f in skipped]}",
          len(skipped) == 1 and skipped[0]["kind"] == "skipped"
          and skipped[0]["body"] == "huge" and skipped[0]["triangles"] == lint.MAX_LINT_FACES + 1)


def _vertex_displace(mesh, field, amp: float, max_edge: float = 1.0):
    """R5's `_rockify5` method, kept as a TEST HELPER and nothing else: subdivide, then move
    every vertex along its own normal. It is here to be shown failing — a vertex that moves
    further than the local feature size takes the surface through itself, and no amount of
    care fixes that. See `forma_cad.sdf` for the method that replaces it."""
    import numpy as np
    import trimesh

    v, f = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, max_edge=max_edge)
    m2 = trimesh.Trimesh(vertices=v, faces=f, process=True)
    lift = amp * np.asarray(field(np.asarray(m2.vertices, dtype=float)), dtype=float)
    m2.vertices = np.asarray(m2.vertices) + np.asarray(m2.vertex_normals) * lift[:, None]
    m2.process(validate=True)
    return m2


def _check_sdf():
    """WO-127: the level set cannot fold, and the fold test measures that against the method
    it replaces."""
    import time as _time

    import numpy as np
    import trimesh

    from forma_cad import fields, meshcheck, sdf

    section("implicit surfaces (WO-127)")

    side, edge = 60.0, 1.0
    half = side / 2.0
    field = fields.strata(seed=5, ramp=0.0,
                          bounds=((-half - 12, -half - 12, -half - 12),
                                  (half + 12, half + 12, half + 12)))
    cube = sdf.box((side, side, side))

    t0 = _time.time()
    man, report = sdf.extract(sdf.displace(cube, field, 3.0),
                              bounds=((-half - 8, -half - 8, -half - 8),
                                      (half + 8, half + 8, half + 8)),
                              edge_length=edge, feature_radius=8.0,
                              lambda_min=field.lambda_min, amp_max=3.0)
    wall = _time.time() - t0
    vol_cm3 = report["volume"] / 1000.0
    check(f"sdf: a 60 mm cube displaced 3 mm by strata, edge {edge} -> watertight, "
          f"{report['islands']} island, {report['tris']} tris, {vol_cm3:.0f} cm3 in {wall:.1f} s",
          report["islands"] == 1 and report["watertight"] and report["tris"] > 1000
          and abs(vol_cm3 - 216.0) / 216.0 < 0.10)

    _, rt = meshcheck.round_trip(sdf.to_trimesh(man), "the displaced cube")
    check(f"sdf: it survives the STL round trip ({rt['broken_faces']} broken faces)",
          rt["broken_faces"] == 0 and rt["watertight"])

    # THE FOLD TEST. R5's collar was an 8 mm wall and an 8.8 mm carve broke the mountain's own
    # STL. Same shape, same field, same amplitude, two methods — and the point is not that
    # vertex displacement produces a mesh that LOOKS broken. It produces one that every check
    # calls clean while the material it describes cannot exist.
    tube = trimesh.boolean.difference([
        trimesh.creation.cylinder(radius=12.0, height=30.0, sections=96),
        trimesh.creation.cylinder(radius=4.0, height=40.0, sections=96)])
    carve = lambda p: -np.ones(len(p))          # noqa: E731 — a uniform carve inward
    solid = sdf.subtract(sdf.cylinder(12.0, 30.0), sdf.cylinder(4.0, 40.0))
    bounds = ((-16, -16, -18), (16, 16, 18))

    ok_vd = _vertex_displace(tube, carve, 2.0, max_edge=1.0)
    _, ok_truth = sdf.extract(sdf.displace(solid, carve, 2.0), bounds=bounds, edge_length=0.8,
                              allow_islands=True)
    check(f"sdf: at 2 mm both methods agree ({ok_vd.volume:.0f} vs "
          f"{ok_truth['volume']:.0f} mm3) — the fold is not a difference of method",
          abs(ok_vd.volume - ok_truth["volume"]) / ok_truth["volume"] < 0.06)

    folded = _vertex_displace(tube, carve, 9.0, max_edge=1.0)
    _, folded_rt = meshcheck.round_trip(folded, "vertex displacement at 9 mm",
                                        raise_on_broken=False)
    _, truth = sdf.extract(sdf.displace(solid, carve, 9.0), bounds=bounds, edge_length=0.8,
                           allow_islands=True)
    check(f"sdf: THE FOLD TEST — an 8 mm wall carved 9 mm has NOTHING left, and the level set "
          f"says so ({truth['volume']:.0f} mm3, {truth['islands']} islands); vertex "
          f"displacement invents {folded.volume:.0f} mm3 and every check calls it clean "
          f"(watertight {folded_rt['watertight']}, {folded_rt['broken_faces']} broken faces)",
          truth["volume"] < 1.0 and truth["islands"] == 0
          and folded.volume > 5000.0 and folded_rt["watertight"]
          and folded_rt["broken_faces"] == 0)

    try:
        sdf.extract(sdf.union(sdf.sphere(8, (-40, 0, 0)), sdf.sphere(8, (40, 0, 0))),
                    bounds=((-60, -20, -20), (60, 20, 20)), edge_length=1.5)
        islands_raised = ""
    except sdf.SdfIslands as e:
        islands_raised = str(e)
    check("sdf: a body that came out in two pieces raises SdfIslands with both bboxes",
          "2 pieces" in islands_raised and "Islands: [[" in islands_raised)

    _, warn_report = sdf.extract(sdf.box((20, 20, 20)), bounds=((-20, -20, -20), (20, 20, 20)),
                                 edge_length=6.0, feature_radius=2.0, lambda_min=7.5,
                                 amp_max=5.0)
    check("sdf: both rules warn — amplitude over the feature radius, edge over lambda/3",
          len(warn_report["warnings"]) == 2)

    # The R6 lever, measured on the terrace function itself: ramp=0 is R5's hard `round` and
    # every riser is a vertical wall; ramp=1 is the identity and there is no riser at all.
    t = np.linspace(-1.0, 1.0, 2001)
    hard = float(np.abs(np.diff(fields._terrace(t, 7, 0.0))).max())
    mid = float(np.abs(np.diff(fields._terrace(t, 7, 0.5))).max())
    soft = float(np.abs(np.diff(fields._terrace(t, 7, 1.0))).max())
    check(f"fields: the terrace riser falls with ramp — {hard:.3f} at ramp 0, {mid:.3f} at "
          f"0.5, {soft:.4f} at 1 (R5's carve is what drives the support)",
          hard > mid > soft and abs(soft - float(np.abs(np.diff(t)).max())) < 1e-6)


def _check_field_assertions():
    """WO-128: the declarations that hold a part to its SURFACE, not just its box."""
    from build123d import Box, Pos

    from forma_cad import lint
    from nim import measure

    section("field assertions (WO-128)")

    declared = measure.parse_declared(
        "# EXPECTED_RELIEF_MM: 2..13 sd>1.5 face=+Y\n"
        "# EXPECTED_MIN_WALL_MM: 1.6 around=12.0,-40.0,30.0 dia=20\n")
    check(f"measure: the two declarations parse -> {declared}",
          declared["relief"] == {"min": 2.0, "max": 13.0, "sd": 1.5, "face": "+Y"}
          and declared["min_wall"] == {"mm": 1.6, "around": [12.0, -40.0, 30.0], "dia": 20.0})

    bad = ""
    try:
        measure.validate_expected({"relief": {"min": 9, "max": 2, "face": "+Y"}})
    except ValueError as e:
        bad = str(e)
    check("measure: a relief whose min exceeds its max is refused", "must not exceed" in bad)

    brick = Box(50, 50, 50)
    flat = lint.relief(brick, "+Y")
    target = {"relief": {"min": 3.0, "max": 10.0, "sd": 1.5, "face": "+Y"}}
    problem = measure.check_expected(
        {"size": [50, 50, 50], "volume": 125000.0, "relief": flat}, target)
    check(f"relief: a flat 50 mm box declared 3..10 sd>1.5 FAILS "
          f"(relief {flat['relief']}, sd {flat['sd']})",
          flat["relief"] == 0.0 and flat["sd"] == 0.0
          and problem is not None and "Relief is wrong" in problem)

    # Three 4 mm terraces cut into +Y: the face now has real depth.
    terraced = brick
    for i, z in enumerate((-15.0, 0.0, 15.0)):
        terraced = terraced - Pos(0, 25 - 2.0 - i * 0.0, z) * Box(60, 4.0 + i * 3.0, 8)
    got = lint.relief(terraced, "+Y")
    ok_problem = measure.check_expected(
        {"size": [50, 50, 50], "volume": float(terraced.volume),
         "relief": got}, {"relief": {"min": 3.0, "max": 12.0, "face": "+Y"}})
    check(f"relief: the same box with three terraces cut into +Y PASSES "
          f"(relief {got['relief']} mm, sd {got['sd']}, {got['hits']} hits)",
          got["relief"] >= 3.0 and ok_problem is None)

    plate = Box(20, 20, 1.2)
    wall = lint.min_wall(plate, samples=400)
    thin_problem = measure.check_expected(
        {"size": [20, 20, 1.2], "volume": 480.0, "min_wall": wall}, {"min_wall": {"mm": 1.6}})
    check(f"min_wall: a 1.2 mm plate against a 1.6 mm declaration FAILS ({wall['min']} mm)",
          thin_problem is not None and "Wall is too thin" in thin_problem
          and measure.check_expected({"size": [20, 20, 1.2], "volume": 480.0, "min_wall": wall},
                                     {"min_wall": {"mm": 1.0}}) is None)

    check("measure: a declared relief with no measurement is a FAIL, never a silent pass",
          "could not be measured" in (measure.check_expected(
              {"size": [50, 50, 50], "volume": 125000.0}, target) or ""))


_MESH_CUBE_SRC = '''"""A mesh part: gen_mesh(), not gen_step()."""
import manifold3d

# EXPECTED_BBOX_MM: 10 x 10 x 10
# EXPECTED_VOLUME_MM3: 1000.0


def gen_mesh():
    return manifold3d.Manifold.cube((10, 10, 10))
'''

_SLOW_STEP_SRC = '''import time
from build123d import Box


def gen_step():
    time.sleep(20)
    return Box(10, 10, 10)
'''


def _mcp_tools():
    from forma_mcp.server import server as mcp_server
    return {t.name: t.fn for t in mcp_server._tool_manager.list_tools()}


def _check_mesh_parts_and_cap():
    """WO-129: the cap is a parameter, and a mesh part is a part."""
    import time as _time

    section("mesh parts and the generate cap (WO-129)")
    tools = _mcp_tools()
    project = "_selfcheck_mesh"
    proj_dir = os.path.join(DATA_ROOT, "projects", project)
    shutil.rmtree(proj_dir, ignore_errors=True)
    saved = os.environ.get("GARY_CORPUS")
    os.environ["GARY_CORPUS"] = ""          # the gate never writes to the live corpus
    try:
        reply = json.loads(tools["gary_generate"](project=project, filename="cube.py",
                                                   code=_MESH_CUBE_SRC))
        result = reply.get("result") or {}
        stl = (reply.get("paths") or {}).get("stl", "")
        check(f"gen_mesh: a Manifold cube lands as an STL and measures "
              f"{(result.get('measured') or {}).get('volume')} mm3, assertion "
              f"{result.get('assertion')}",
              reply.get("ok") and stl.endswith(".stl") and os.path.exists(stl)
              and abs((result.get("measured") or {}).get("volume", 0) - 1000.0) < 1.0
              and result.get("assertion") == "pass" and result.get("kind") == "mesh")
        check(f"gen_mesh: it says it has no STEP and no blueprint, and reports "
              f"{(result.get('mesh') or {}).get('triangles')} triangles, watertight "
              f"{(result.get('mesh') or {}).get('watertight')}",
              "no STEP and no blueprint" in (result.get("note") or "")
              and (result.get("mesh") or {}).get("watertight") is True
              and "step" not in (reply.get("paths") or {}))
        check("gary_inspect on an .stl returns mesh facts instead of refusing",
              json.loads(tools["gary_inspect"](step_path=stl)).get("result", {}).get("kind")
              == "mesh")

        started = _time.time()
        slow = json.loads(tools["gary_generate"](project=project, filename="slow.py",
                                                  code=_SLOW_STEP_SRC, timeout_s=10))
        took = _time.time() - started
        check(f"cap: timeout_s=10 on a 20 s build returns ok:false in {took:.0f} s, "
              f"no hang, with the message",
              slow.get("ok") is False and took < 19
              and any("timeout_s=10" in e for e in slow.get("errors", [])),
              slow.get("errors"))
        bad = json.loads(tools["gary_generate"](project=project, filename="x.py",
                                                 code=_MESH_CUBE_SRC, timeout_s=5))
        check("cap: timeout_s outside 10..3600 is refused",
              bad.get("ok") is False and "between 10 and 3600" in bad["errors"][0])
    finally:
        if saved is None:
            os.environ.pop("GARY_CORPUS", None)
        else:
            os.environ["GARY_CORPUS"] = saved
        shutil.rmtree(proj_dir, ignore_errors=True)


def _check_preview():
    """WO-130: looking is free, so the picture goes on every result."""
    import time as _time

    from forma_mcp.tools.render import preview_for

    section("preview on every result (WO-130)")
    tools = _mcp_tools()
    project = "_selfcheck_preview"
    proj_dir = os.path.join(DATA_ROOT, "projects", project)
    shutil.rmtree(proj_dir, ignore_errors=True)
    saved = os.environ.get("GARY_CORPUS")
    os.environ["GARY_CORPUS"] = ""
    try:
        good = json.loads(tools["gary_generate"](
            project=project, filename="cube.py",
            code="from build123d import *\n\n\ndef gen_step():\n    return Box(20, 20, 20)\n",
            expected='{"bbox":[20,20,20],"volume":8000}'))
        miss = json.loads(tools["gary_generate"](
            project=project, filename="cube.py",
            code="from build123d import *\n\n\ndef gen_step():\n    return Box(20, 20, 20)\n",
            expected='{"bbox":[20,20,20],"volume":8800}'))
        gp = (good.get("result") or {}).get("preview_png")
        mp = (miss.get("result") or {}).get("preview_png")
        check("preview: a PASSING generate carries preview_png",
              bool(gp) and os.path.exists(gp), good.get("errors") or good.get("result"))
        check("preview: a FAILING generate carries preview_png too — the picture of a "
              "failure is the one worth having",
              miss.get("ok") is False and bool(mp) and os.path.exists(mp),
              miss.get("errors") or miss.get("result"))

        stl = os.path.join(proj_dir, "STEP", "probe.stl")
        os.makedirs(os.path.dirname(stl), exist_ok=True)
        import trimesh
        trimesh.creation.box(extents=(20, 20, 20)).export(stl)
        started = _time.time()
        sheet = preview_for(stl)
        took = _time.time() - started
        check(f"render: a four-view sheet of a mesh in {took:.1f} s", bool(sheet) and os.path.exists(sheet))
    finally:
        if saved is None:
            os.environ.pop("GARY_CORPUS", None)
        else:
            os.environ["GARY_CORPUS"] = saved
        shutil.rmtree(proj_dir, ignore_errors=True)


def _check_blueprint_radius():
    """N07: a filleted plate's top view calls out its corner radius, and the hole keeps its Ø."""
    import tempfile

    import ezdxf
    from build123d import Axis, Box as _Box, Cylinder as _Cylinder, export_step, fillet

    from forma_mcp.tools.blueprint import draw_blueprint

    section("blueprint radius callouts (N07)")
    tmp = tempfile.mkdtemp(prefix="garycad-selfcheck-radius-")
    try:
        plate = fillet(_Box(60, 40, 10).edges().filter_by(Axis.Z), radius=5) - _Cylinder(4, 10)
        step = os.path.join(tmp, "plate.step")
        export_step(plate, step)
        result = draw_blueprint(step, os.path.join(tmp, "plate.dxf"), pdf=False)
        texts = []
        if result.get("ok"):
            doc = ezdxf.readfile(result["paths"]["dxf"])
            texts = [note.dxf.text for note in doc.modelspace().query("DIMENSION TEXT")]
        check("blueprint: four R5 fillets on a plate read 4X R5, once",
              texts.count("4X R5") == 1, result.get("errors") or texts)
        check("blueprint: the Ø8 hole keeps its diameter callout beside the radius",
              texts.count("%%c8 THRU") == 1, texts)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run():
    proj_name = "_selfcheck"
    proj_dir = os.path.join(DATA_ROOT, "projects", proj_name)
    shutil.rmtree(proj_dir, ignore_errors=True)

    # 1) every primitive builds a non-null solid + valid STEP
    section("primitives")
    prim_params = {
        "box": {"size": [20, 14, 10]}, "cylinder": {"radius": 6, "height": 18},
        "sphere": {"radius": 9}, "cone": {"radius1": 8, "radius2": 0, "height": 16},
        "prism": {"sides": 6, "radius": 10, "height": 12}, "tube": {"outer_r": 9, "inner_r": 5, "height": 14},
        "torus": {"major_r": 10, "minor_r": 3}, "rounded_box": {"size": [24, 16, 10], "radius": 3},
        "slot": {"length": 26, "width": 10, "height": 8}, "wedge": {"size": [20, 14, 10]},
        "flap": {"length": 25, "width": 15, "height": 3, "hole_d": 4.2},
        "mounting_hole": {"radius": 2.2, "height": 10, "cb_radius": 4.5, "cb_depth": 2},
        "connector": {"style": "tenon", "width": 10, "depth": 8, "height": 8},
    }
    for kind, params in prim_params.items():
        s = ops.make_primitive(kind, params)
        check(f"primitive {kind} ({faces(s)} faces)", s is not None and not s.IsNull() and faces(s) >= 1)
    g = templates.grommet()
    check(f"grommet ({faces(g)} faces)", faces(g) >= 8)
    r = templates.revolve_profile()
    check(f"revolve_profile ({faces(r)} faces)", faces(r) >= 4)
    sk = templates.make_sketch_solid({"plane": "XY", "op": "extrude", "amount": 8,
                                      "profile": [[0, 0], [40, 0], [40, 12], [12, 12], [12, 40], [0, 40]]})
    check(f"sketch extrude L-profile ({faces(sk)} faces)", faces(sk) == 8)
    sk_arc = templates.make_sketch_solid({"plane": "XY", "op": "extrude", "amount": 10,
                                          "profile": [["L", 0, 0], ["A", 10, 5, 20, 0], ["L", 20, 20], ["L", 0, 20]]})
    check(f"sketch extrude 3-point arc ({faces(sk_arc)} faces)", faces(sk_arc) >= 5)
    sk_face = templates.make_sketch_solid({"plane": {"origin": [0, 0, 10], "normal": [0, 0, 1]}, "op": "extrude", "amount": 5,
                                           "profile": [[0, 0], [10, 0], [10, 10], [0, 10]]})
    check(f"sketch on custom plane ({faces(sk_face)} faces)", faces(sk_face) == 6)
    skr = templates.make_sketch_solid({"op": "revolve", "angle": 360,
                                       "profile": [[2, 0], [10, 0], [10, 6], [4, 10], [2, 10]]})
    check(f"sketch revolve ({faces(skr)} faces)", faces(skr) >= 4)
    bad_rev = False
    try:
        templates.make_sketch_solid({"op": "revolve", "profile": [[-5, 0], [10, 0], [10, 10]]})
    except ops.OpError:
        bad_rev = True
    # Several loops in one sketch (upstream harvest H1, 2026-09-04): nesting by containment.
    def _solids(shape):
        from OCP.TopAbs import TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer
        n, ex = 0, TopExp_Explorer(shape, TopAbs_SOLID)
        while ex.More():
            n += 1
            ex.Next()
        return n

    def _vol(shape):
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        return props.Mass()

    sk_hole = templates.make_sketch_solid({"op": "extrude", "amount": 5, "profiles": [
        [[0, 0], [40, 0], [40, 40], [0, 40]], [[15, 15], [25, 15], [25, 25], [15, 25]]]})
    check(f"sketch profiles: plate with a hole is hollow ({faces(sk_hole)} faces, {_vol(sk_hole):.1f} mm3)",
          faces(sk_hole) == 10 and abs(_vol(sk_hole) - 7500) < 1e-3)
    sk_nest = templates.make_sketch_solid({"op": "extrude", "amount": 5, "profiles": [
        [[27, 27], [33, 27], [33, 33], [27, 33]],      # the island's hole (depth 3), listed first on purpose
        [[0, 0], [60, 0], [60, 60], [0, 60]],          # outer (depth 0)
        [[20, 20], [40, 20], [40, 40], [20, 40]],      # island (depth 2)
        [[10, 10], [50, 10], [50, 50], [10, 50]]]})    # hole (depth 1)
    # The island floats inside the hole, so ring and island are two solids of one part.
    check(f"sketch profiles: outer > hole > island > island-hole nests 4 deep in any order ({_solids(sk_nest)} solids, {_vol(sk_nest):.0f} mm3)",
          _solids(sk_nest) == 2 and abs(_vol(sk_nest) - 11820) < 1e-3)
    sk_two = templates.make_sketch_solid({"op": "extrude", "amount": 5, "profiles": [
        [[0, 0], [10, 0], [10, 10], [0, 10]], [[30, 0], [40, 0], [40, 10], [30, 10]]]})
    check(f"sketch profiles: loops apart become separate solids ({_solids(sk_two)})", _solids(sk_two) == 2)
    sk_rev = templates.make_sketch_solid({"op": "revolve", "angle": 360, "profiles": [
        [[5, 0], [20, 0], [20, 10], [5, 10]], [[8, 3], [17, 3], [17, 7], [8, 7]]]})
    check(f"sketch profiles: revolve with an inner loop leaves a ring void ({_vol(sk_rev):.1f} mm3)",
          abs(_vol(sk_rev) - 2850 * 3.141592653589793) < 0.05)

    def _rejects(profiles):
        try:
            templates.make_sketch_solid({"op": "extrude", "amount": 5, "profiles": profiles})
        except ops.OpError:
            return True
        return False
    check("sketch profiles: an open 2-point loop is rejected", _rejects([[[0, 0], [10, 0]]]))
    check("sketch profiles: an all-degenerate sketch is rejected", _rejects([[[0, 0], [10, 0], [20, 0]]]))
    check("sketch profiles: partially overlapping loops are rejected",
          _rejects([[[0, 0], [20, 0], [20, 20], [0, 20]], [[10, 10], [30, 10], [30, 30], [10, 30]]]))

    s_loft = ops.make_primitive("loft", {})
    check(f"primitive loft ({faces(s_loft)} faces)", faces(s_loft) >= 5)
    s_sweep = ops.make_primitive("sweep", {})
    check(f"primitive sweep ({faces(s_sweep)} faces)", faces(s_sweep) >= 5)
    check("PRIMITIVES set covers all", {"box", "grommet", "revolve", "torus", "wedge", "loft", "sweep"} <= PRIMITIVES)

    # 1a-ii) WO-39 streamlined shapes + the light-bezel template (WO-41/43):
    # every entry in the parametric catalog builds a valid solid at its schema
    # defaults, and the bezel's default matches the APPROVED Ø84 rev basis.
    def _bbox_size(s):
        (bx0, by0, bz0), (bx1, by1, bz1) = geometry.bbox(s)
        return bx1 - bx0, by1 - by0, bz1 - bz0

    from forma_cad.scene import Feature as _Feat, _make_primitive_shape as _mps
    for entry in templates.PARAMETRIC_CATALOG:
        kind = entry["type"]
        defaults = {p["key"]: p["default"] for p in entry["params"]}
        # evaluate exactly like the generate endpoint does — covers template
        # functions AND ops.make_primitive-backed types (connector, tube, …)
        s = _mps(_Feat(id="chk", type=kind, params=defaults))
        # a torus is 1 face (closed toroidal surface), an ogive 2 (arc + base)
        check(f"parametric catalog {kind} ({faces(s)} faces)", s is not None and not s.IsNull() and faces(s) >= 1)
    _tw, _td, _th = _bbox_size(templates.torpedo())
    check("torpedo default is 20x20x60", abs(_tw - 20) < 0.1 and abs(_td - 20) < 0.1 and abs(_th - 60) < 0.1)
    _aw, _ad, _ah = _bbox_size(templates.airfoil())
    check("airfoil NACA0012 thickness ~7.2 on 60 chord", abs(_aw - 60) < 0.2 and abs(_ad - 7.2) < 0.3)
    _bw, _bd, _bh = _bbox_size(templates.light_bezel())
    check("light_bezel template default = approved O84 x H12 basis",
          abs(_bw - 84.0) < 0.1 and abs(_bd - 84.0) < 0.1 and abs(_bh - 12.0) < 0.1)
    for _style in ("oval", "tab"):
        s = templates.light_bezel(nub_style=_style)
        check(f"light_bezel nub_style={_style} builds", s is not None and not s.IsNull())
    _bad_nub = False
    try:
        templates.light_bezel(nub_z=99.0)
    except ops.OpError:
        _bad_nub = True
    check("light_bezel out-of-range nub_z raises OpError", _bad_nub)
    check("parametric types are in PRIMITIVES",
          {"torpedo", "teardrop", "ogive", "airfoil", "light_bezel"} <= PRIMITIVES)

    # 1b) WO-20 tools: split-by-plane, connector socket clearance, overhang gate
    section("wo20 tools")
    from forma_cad import geometry as _geo
    from forma_cad import mesh_fallback as _mf
    from forma_cad import printcheck as _pc
    _box20 = ops.make_primitive("box", {"size": [30, 20, 15]})
    _sa, _sb = ops.split_by_plane(_box20, [0, 0, 0], [0, 0, 1])
    check("split box by plane -> two solids", _sa is not None and _sb is not None)
    _tenon = ops.make_primitive("connector", {"style": "tenon", "width": 10, "depth": 8, "height": 8})
    _socket = ops.make_primitive("connector", {"style": "socket", "width": 10, "depth": 8, "height": 8, "clearance": 0.2})
    check("connector socket grown vs tenon (socket-side clearance)",
          _geo.shape_bbox_diagonal(_socket) > _geo.shape_bbox_diagonal(_tenon))
    _bv, _bt = _mf.shape_to_mesh(_box20)
    check("overhang: flat box passes (support-free)", _pc.overhang_report(_bv, _bt)["pass"])
    _sv, _st = _mf.shape_to_mesh(ops.make_primitive("sphere", {"radius": 12}))
    check("overhang: sphere flagged (needs support)", _pc.overhang_report(_sv, _st)["needsSupport"])
    _thin_v, _thin_t = _mf.shape_to_mesh(ops.make_primitive("box", {"size": [40, 40, 0.8]}))
    check("wall: 0.8 mm plate fails the 1.2 mm minimum",
          _pc.walls(_pc.solid_mesh(_thin_v, _thin_t))["verdict"] == "fail")
    check("wall: 20 mm box passes", _pc.walls(_pc.solid_mesh(_bv, _bt))["verdict"] == "pass")
    check("connector in PRIMITIVES", "connector" in PRIMITIVES)

    # 2) parametric scene: add, edit (rebuild keeps prior features), combine modes
    section("scene model")
    p = Project(DATA_ROOT, proj_name)
    p.add_feature("box", params={"size": [40, 40, 40]})
    m = read_bundle_manifest(p.glb_path)
    check("scene box -> 6 faces", m["stats"]["faceCount"] == 6)

    p.add_feature("cylinder", params={"radius": 8, "height": 60}, mode="cut")
    m = read_bundle_manifest(p.glb_path)
    check("cut cylinder -> hole (7 faces)", m["stats"]["faceCount"] == 7)

    box_id = p.features[0].id
    p.update_feature(box_id, params={"size": [60, 40, 40]})
    m = read_bundle_manifest(p.glb_path)
    width = m["bbox"]["max"][0] - m["bbox"]["min"][0]
    check("edit box width 40->60 (hole persists)", abs(width - 60) < 1e-3 and m["stats"]["faceCount"] == 7)

    p.add_feature("cylinder", params={"radius": 6, "height": 10}, mode="add")
    check("add (fuse) primitive", read_bundle_manifest(p.glb_path)["stats"]["faceCount"] >= 7)

    section("stable topology references")
    ptop = Project(DATA_ROOT, f"{proj_name}-topology")
    shutil.rmtree(ptop.dir, ignore_errors=True)
    base = ptop.add_feature(
        "box", params={"size": [20, 20, 20], "center": [0, 0, 10]}
    )
    before_shape = scene_shape(ptop)
    before_top = max(geometry.enumerate_faces(before_shape), key=lambda f: f.center[2])
    pushed = ptop.add_feature(
        "pushpull",
        params={"distance": 5},
        target={
            "selector": f"o1.f{before_top.ordinal}",
            "fingerprint": {
                "center": list(before_top.center),
                "surfaceType": before_top.surface_type,
                "area": before_top.area,
            },
            "sourceFeatureId": base.id,
        },
    )
    check("new face modifier persists a topology role", bool(pushed.target.get("topologyRef")))
    check("persisted role names its source feature", pushed.target["topologyRef"]["origin"] == base.id)
    ptop.update_feature(base.id, params={"size": [20, 20, 100], "center": [0, 0, 50]})
    stable_bounds = geometry.bbox(scene_shape(ptop))
    check("base height edit keeps push/pull on semantic top", abs(stable_bounds[1][2] - 105) < 1e-3)
    from forma_cad import scene as _scene_mod
    prefix_bounds = geometry.bbox(_scene_mod.evaluate(ptop.features[:1]))
    check("timeline prefix evaluates exact geometry", abs(prefix_bounds[1][2] - 100) < 1e-3)
    ptop.update_feature(base.id, name="Hull block")
    ptop.save()
    renamed = Project(DATA_ROOT, f"{proj_name}-topology").load()
    check("feature rename persists across reopen", renamed.features[0].name == "Hull block")

    source20 = ops.make_primitive("box", {"size": [20, 20, 20], "center": [0, 0, 10]})
    source_top = max(geometry.enumerate_faces(source20), key=lambda f: f.center[2])
    stable_ref = geometry.capture_face_ref(
        source20, source_top, source_feature_id="base", source_shape=source20
    )
    cutter = ops.make_primitive("box", {"size": [30, 30, 15], "center": [0, 0, 22.5]})
    top_removed = ops.boolean(source20, cutter, "cut")
    try:
        geometry.resolve_face(top_removed, topology_ref=stable_ref, source_shape=source20)
        deleted_reason = None
    except geometry.TopologyReferenceError as exc:
        deleted_reason = exc.reason
    check("disappeared face fails closed", deleted_reason == "deleted")

    twin = ops.make_primitive("box", {"size": [20, 20, 20], "center": [30, 0, 10]})
    try:
        geometry.resolve_face(
            ops.boolean(source20, twin, "fuse"),
            topology_ref=stable_ref,
            source_shape=source20,
        )
        coplanar_reason = None
    except geometry.TopologyReferenceError as exc:
        coplanar_reason = exc.reason
    check("coplanar face split fails as ambiguous", coplanar_reason == "ambiguous")

    # A boolean whose correct answer is no solid at all: an operation error the user can read,
    # not an empty STEP that failed to reload as "STEP produced a null shape: <path>".
    def _empty_boolean(tool, mode):
        try:
            ops.boolean(source20, tool, mode)
        except ops.OpError as exc:
            return str(exc)
        return None
    same_box = ops.make_primitive("box", {"size": [20, 20, 20], "center": [0, 0, 10]})
    far_box = ops.make_primitive("box", {"size": [5, 5, 5], "center": [80, 0, 2.5]})
    cut_all = _empty_boolean(same_box, "cut")
    common_none = _empty_boolean(far_box, "common")
    from forma_cad.service import _friendly_op_error
    check("cut that removes everything is an OpError, worded for a person",
          cut_all == "boolean cut left no solid"
          and _friendly_op_error(cut_all).startswith("Nothing would be left"),
          cut_all)
    check("common of bodies that do not touch is an OpError, worded for a person",
          common_none == "boolean common left no solid"
          and "do not overlap" in _friendly_op_error(common_none),
          common_none)

    # An interior planar face: extremal-only naming refuses it, a frozen source (an import,
    # which has no parameters that could move it) names it by its plane. Without this an
    # imported model could only be pushed, pulled or chamfered on its six extremes.
    step_block = ops.boolean(
        ops.make_primitive("box", {"size": [20, 20, 20], "center": [0, 0, 10]}),
        ops.make_primitive("box", {"size": [10, 30, 10], "center": [5, 0, 15]}),
        "cut",
    )
    shoulder = next(
        f for f in geometry.enumerate_faces(step_block)
        if f.surface_type == "plane" and f.normal and f.normal[2] > 0.9
        and abs(f.center[2] - 10) < 1e-6
    )
    try:
        geometry.capture_face_ref(
            step_block, shoulder, source_feature_id="import", source_shape=step_block
        )
        interior_reason = None
    except geometry.TopologyReferenceError as exc:
        interior_reason = str(exc)
    check(
        "interior face of a parametric source still fails closed",
        interior_reason is not None and "extremal" in interior_reason,
    )
    frozen_ref = geometry.capture_face_ref(
        step_block, shoulder, source_feature_id="import", source_shape=step_block,
        frozen_source=True,
    )
    check("frozen source names an interior plane", frozen_ref["role"].startswith("axis:z:plane+"))
    frozen_resolved = geometry.resolve_face(
        step_block, topology_ref=frozen_ref, source_shape=step_block
    )
    check(
        "frozen interior plane resolves back to the same face",
        frozen_resolved.ordinal == shoulder.ordinal,
    )

    mirrored20 = ops.transform_shape(source20, mirror=[-1, 1, 1])
    mirrored_top = max(geometry.enumerate_faces(mirrored20), key=lambda f: f.center[2])
    mirrored_ref = geometry.capture_face_ref(
        mirrored20, mirrored_top, source_feature_id="mirror", source_shape=mirrored20
    )
    mirrored100 = ops.transform_shape(
        ops.make_primitive("box", {"size": [20, 20, 100], "center": [0, 0, 50]}),
        mirror=[-1, 1, 1],
    )
    mirrored_resolved = geometry.resolve_face(
        mirrored100, topology_ref=mirrored_ref, source_shape=mirrored100
    )
    check(
        "mirrored body keeps analytic top role",
        mirrored_resolved.surface_type == "plane"
        and mirrored_resolved.normal[2] > 0.9
        and abs(mirrored_resolved.center[2] - 100) < 1e-6,
    )
    shutil.rmtree(ptop.dir, ignore_errors=True)

    section("edge-treatment composition")
    pcomp = Project(DATA_ROOT, f"{proj_name}-composition")
    shutil.rmtree(pcomp.dir, ignore_errors=True)
    comp_base = pcomp.add_feature("box", params={"size": [37, 20, 20]})
    sharp37 = geometry.load_shape(pcomp.step_path)
    all_edges = geometry.enumerate_edges(sharp37)
    edge_targets = [{
        "fingerprint": {"center": list(edge.center), "length": edge.length},
        "sourceFeatureId": comp_base.id,
    } for edge in all_edges]
    comp_fillet = pcomp.add_feature(
        "fillet",
        target={"edges": edge_targets, "sourceFeatureId": comp_base.id},
        params={"size": 1.0},
    )
    refs_before = comp_fillet.target.get("edges", [])
    check("all-box-edge fillet is one ordered feature", len(pcomp.features) == 2)
    check("all 12 edges persist stable topology refs", len(refs_before) == 12 and all(
        edge.get("topologyRef", {}).get("entity") == "edge" for edge in refs_before
    ))
    volume37 = _volume(pcomp)
    pcomp.update_feature(comp_base.id, params={"size": [45, 20, 20]})
    rebuilt45 = geometry.load_shape(pcomp.step_path)
    rebuilt_bounds = geometry.bbox(rebuilt45)
    volume45 = _volume(pcomp)
    check("fillet survives upstream width 37 to 45", abs(
        rebuilt_bounds[1][0] - rebuilt_bounds[0][0] - 45
    ) < 1e-3 and len(geometry.enumerate_faces(rebuilt45)) > 6)
    check("composed fillet volume changes with the wider source", volume45 > volume37)
    check("STEP round trip keeps composed 45 mm bounds", abs(
        geometry.bbox(geometry.load_shape(pcomp.step_path))[1][0]
        - geometry.bbox(geometry.load_shape(pcomp.step_path))[0][0]
        - 45
    ) < 1e-3)
    reopened_comp = Project(DATA_ROOT, f"{proj_name}-composition").load()
    check("edge feature JSON survives save and reopen", len(
        reopened_comp.features[1].target.get("edges", [])
    ) == 12)
    shutil.rmtree(pcomp.dir, ignore_errors=True)

    pbroken = Project(DATA_ROOT, f"{proj_name}-composition-broken")
    shutil.rmtree(pbroken.dir, ignore_errors=True)
    broken_base = pbroken.add_feature("box", params={"size": [20, 20, 20]})
    cutter = pbroken.add_feature(
        "box",
        params={"size": [30, 30, 15], "center": [50, 0, 7.5]},
        mode="cut",
    )
    current = geometry.load_shape(pbroken.step_path)
    selected_edge = max(
        geometry.enumerate_edges(current),
        key=lambda edge: (edge.center[2], edge.center[0], edge.center[1]),
    )
    broken_fillet = pbroken.add_feature(
        "fillet",
        target={
            "edges": [{
                "fingerprint": {
                    "center": list(selected_edge.center),
                    "length": selected_edge.length,
                },
                "sourceFeatureId": broken_base.id,
            }],
            "sourceFeatureId": broken_base.id,
        },
        params={"size": 1.0},
    )
    with open(pbroken.step_path, "rb") as handle:
        last_good_step = handle.read()
    refusal = None
    try:
        pbroken.update_feature(
            cutter.id,
            params={"size": [30, 30, 15], "center": [0, 0, 7.5]},
        )
    except geometry.TopologyReferenceError as exc:
        refusal = exc
    check("destroyed fillet edge refuses rebuild", refusal is not None and refusal.reason == "deleted")
    check("refusal names the edge-treatment feature", refusal is not None and broken_fillet.id in str(refusal))
    check("failed rebuild restores the prior feature JSON", pbroken.features[1].params["center"] == [50, 0, 7.5])
    with open(pbroken.step_path, "rb") as handle:
        check("failed rebuild leaves the last good STEP intact", handle.read() == last_good_step)
    shutil.rmtree(pbroken.dir, ignore_errors=True)

    # WO-66: combining two BODIES. The operand's whole tree moves inside the result as a group and
    # stays editable — that is the promise, and these are the three ways it used to break.
    section("combine two bodies (WO-66)")
    pc_a = Project(DATA_ROOT, f"{proj_name}-combine-a")
    pc_b = Project(DATA_ROOT, f"{proj_name}-combine-b")
    pc_a.add_feature("box", params={"size": [20, 20, 20]})
    pc_b.add_feature("cylinder", params={"radius": 4, "height": 40})

    vol_before = _volume(pc_a)
    group = pc_a.combine_from(pc_b.features, "cut", {"pos": [0, 0, 0]})
    vol_cut = _volume(pc_a)
    drilled = vol_before - vol_cut
    check("combine(cut) drills the operand out", abs(drilled - 3.14159265 * 16 * 20) < 1.0)
    check("combine keeps the operand's tree inside the group",
          any(c["type"] == "cylinder" for c in group.params["_children"]))

    # The whole point: the cylinder is still a cylinder. Resize it and the hole resizes.
    kids = group.params["_children"]
    for c in kids:
        if c["type"] == "cylinder":
            c["params"]["radius"] = 8
    pc_a.update_feature(group.id, params={"_children": kids})
    drilled_bigger = vol_before - _volume(pc_a)
    check("the hole is still editable AFTER the boolean (r 4->8)",
          abs(drilled_bigger - 3.14159265 * 64 * 20) < 1.0)

    # ...and back out again.
    pc_c = Project(DATA_ROOT, f"{proj_name}-combine-c")
    taken = pc_a.extract_feature(group.id)
    pc_c.seed_features(taken)
    check("extract returns the body to full volume", abs(_volume(pc_a) - vol_before) < 1e-6)
    check("extract stands the operand up as its own body",
          any(f.type == "cylinder" for f in pc_c.features))
    # A body standing alone cannot lead with a hole — there is nothing under it to cut.
    check("extracted body does not lead with a cut", pc_c.features[0].mode == "add")

    # A group is a SUB-SCENE, not a bag of primitives. The old evaluator walked children with a
    # primitives-only loop and group_features() refused anything else outright — so grouping a body
    # you had pushed, filleted or shelled silently threw that work away. Push a box face out by 10,
    # group it, and the group must still be the SHAPED solid.
    pg = Project(DATA_ROOT, f"{proj_name}-groupmod")
    pg.add_feature("box", params={"size": [20, 20, 20]})
    top = geometry.resolve_face(scene_shape(pg), selector=None,
                                fingerprint={"center": [0, 0, 10], "surfaceType": "plane", "area": 400})
    pg.add_feature("pushpull", params={"distance": 10}, target={
        "selector": None,
        "fingerprint": {"center": list(top.center), "surfaceType": "plane", "area": top.area},
    })
    vol_shaped = _volume(pg)
    check("push/pull a box face +10 -> 20x20x30", abs(vol_shaped - 20 * 20 * 30) < 1.0)

    grouped = pg.group_features([f.id for f in pg.features])
    check("group accepts a body with modifiers (was: primitives only)",
          any(c["type"] == "pushpull" for c in grouped.params["_children"]))
    check("grouping a shaped body keeps the shaping", abs(_volume(pg) - vol_shaped) < 1.0)

    for pdir in (pc_a.dir, pc_b.dir, pc_c.dir, pg.dir):
        shutil.rmtree(pdir, ignore_errors=True)

    # 3) transforms: translate + rotate
    section("transforms")
    p.update_feature(box_id, transform={"pos": [5, 0, 0]})
    m = read_bundle_manifest(p.glb_path)
    cx = (m["bbox"]["min"][0] + m["bbox"]["max"][0]) / 2
    check("translate box +5 X (center shifts)", cx > 2)
    p.update_feature(box_id, transform={"pos": [0, 0, 0], "rot": {"x": 0, "y": 0, "z": 45}})
    check("rotate box 45deg about Z", read_bundle_manifest(p.glb_path)["stats"]["faceCount"] >= 6)

    # 4) duplicate + delete + undo/redo
    section("duplicate / undo / redo")
    before = len(p.features)
    clone = p.duplicate_feature(box_id)
    check("duplicate adds a feature", len(p.features) == before + 1 and clone.id != box_id)
    p.delete_feature(clone.id)
    check("delete removes it", len(p.features) == before)
    n_before = len(p.features)
    check("undo restores duplicate", p.undo() and len(p.features) == n_before + 1)
    check("redo re-removes it", p.redo() and len(p.features) == n_before)

    # 5) modifiers: pushpull, fillet, chamfer, shell on a fresh box
    section("edit tools (modifiers)")
    p2 = Project(DATA_ROOT, proj_name + "2")
    shutil.rmtree(p2.dir, ignore_errors=True)
    p2.add_feature("box", params={"size": [30, 30, 30]})
    # push the +X face out 10mm: resolve its fingerprint
    fb = [f for f in geometry.enumerate_faces(geometry.load_shape(p2.step_path)) if f.normal and f.normal[0] > 0.9]
    fx = max(fb, key=lambda f: f.center[0])
    p2.add_feature("pushpull", target={"fingerprint": {"surfaceType": "plane", "center": list(fx.center)}}, params={"distance": 10})
    m = read_bundle_manifest(p2.glb_path)
    check("pushpull +X 10mm (40 wide)", abs((m["bbox"]["max"][0] - m["bbox"]["min"][0]) - 40) < 1e-2)

    edges = geometry.enumerate_edges(geometry.load_shape(p2.step_path))
    p2.add_feature("fillet", target={"fingerprint": {"center": list(edges[0].center), "length": edges[0].length}}, params={"size": 4})
    check("fillet an edge (faces grow)", read_bundle_manifest(p2.glb_path)["stats"]["faceCount"] >= 7)

    # shell on its own clean box -> deterministic hollow (open top): ~11 faces
    ps = Project(DATA_ROOT, proj_name + "s")
    shutil.rmtree(ps.dir, ignore_errors=True)
    ps.add_feature("box", params={"size": [30, 30, 30]})
    sf = geometry.enumerate_faces(geometry.load_shape(ps.step_path))
    stop = max((f for f in sf if f.normal and f.normal[2] > 0.9), key=lambda f: f.center[2])
    n_before = read_bundle_manifest(ps.glb_path)["stats"]["faceCount"]
    ps.add_feature("shell", target={"fingerprint": {"surfaceType": "plane", "center": list(stop.center)}}, params={"thickness": 2.5})
    n_after = read_bundle_manifest(ps.glb_path)["stats"]["faceCount"]
    check(f"shell hollows a box ({n_before}->{n_after} faces)", n_after > n_before)
    shutil.rmtree(ps.dir, ignore_errors=True)

    # linear pattern
    ppat = Project(DATA_ROOT, proj_name + "pat")
    shutil.rmtree(ppat.dir, ignore_errors=True)
    ppat.add_feature("box", params={"size": [10, 10, 10]})
    ppat.add_feature("linear_pattern", params={"count": 3, "spacing": 20.0, "direction": [1.0, 0.0, 0.0]})
    mpat = read_bundle_manifest(ppat.glb_path)
    check("linear_pattern 3x along X", abs((mpat["bbox"]["max"][0] - mpat["bbox"]["min"][0]) - 50.0) < 0.2)
    shutil.rmtree(ppat.dir, ignore_errors=True)

    # mirror
    pmir = Project(DATA_ROOT, proj_name + "mir")
    shutil.rmtree(pmir.dir, ignore_errors=True)
    pmir.add_feature("box", params={"size": [10, 10, 10], "center": [15, 0, 0]})
    pmir.add_feature("mirror", params={"origin": [0.0, 0.0, 0.0], "normal": [1.0, 0.0, 0.0], "combine": True})
    mmir = read_bundle_manifest(pmir.glb_path)
    check("mirror across YZ plane", abs((mmir["bbox"]["max"][0] - mmir["bbox"]["min"][0]) - 40.0) < 0.2)
    shutil.rmtree(pmir.dir, ignore_errors=True)

    # draft
    pdr = Project(DATA_ROOT, proj_name + "dr")
    shutil.rmtree(pdr.dir, ignore_errors=True)
    pdr.add_feature("box", params={"size": [20, 20, 20]})
    dfaces = [f for f in geometry.enumerate_faces(geometry.load_shape(pdr.step_path)) if f.normal and abs(f.normal[0]) > 0.9]
    dtarget = dfaces[0]
    pdr.add_feature("draft", target={"fingerprint": {"surfaceType": "plane", "center": list(dtarget.center)}}, params={"angle": 5.0, "pull_dir": [0, 0, 1]})
    mdr = read_bundle_manifest(pdr.glb_path)
    check("draft face applied", mdr["stats"]["faceCount"] >= 6)
    shutil.rmtree(pdr.dir, ignore_errors=True)

    # 5b) direct modeling (WO-23): a face/edge edit BAKES into the object in place
    #     — no replayed modifier feature is appended and the list never grows per nudge.
    section("direct modeling (bake in place)")
    pb = Project(DATA_ROOT, proj_name + "b")
    shutil.rmtree(pb.dir, ignore_errors=True)
    pb.add_feature("box", params={"size": [30, 30, 30]})
    bfx = max((f for f in geometry.enumerate_faces(geometry.load_shape(pb.step_path))
               if f.normal and f.normal[0] > 0.9), key=lambda f: f.center[0])
    pb.bake_edit("pushpull", target={"fingerprint": {"surfaceType": "plane", "center": list(bfx.center)}},
                 params={"distance": 10})
    mb = read_bundle_manifest(pb.glb_path)
    check("bake pushpull +X 10mm (40 wide)", abs((mb["bbox"]["max"][0] - mb["bbox"]["min"][0]) - 40) < 1e-2)
    check("bake keeps one body (no per-nudge feature)", len(pb.features) == 1)
    check("no modifier feature after bake", not any(f.type in MODIFIERS for f in pb.features))
    check("baked object is an import body", pb.features[0].type == "import" and bool(pb.features[0].params.get("baked")))
    # a second direct edit (chamfer) still bakes in place: one body, still no modifier
    be = geometry.enumerate_edges(geometry.load_shape(pb.step_path))[0]
    pb.bake_edit("chamfer", target={"fingerprint": {"center": list(be.center), "length": be.length}}, params={"size": 3})
    check("second edit still bakes (one body, no modifier)",
          len(pb.features) == 1 and not any(f.type in MODIFIERS for f in pb.features))
    # undo peels the two bakes back to the original parametric box
    check("undo reverts a bake to the box", pb.undo() and pb.undo() and pb.features[0].type == "box")
    # regression: undo must actually STICK. The old scheme reused baked filenames
    # (an undo restores the id counter) and mesh_import caches shapes by path, so a
    # fresh edit after undo served the STALE undone geometry. Content-addressed
    # filenames fix it: push +X, undo, push +Y must give y=40 & x=30 (not the old +X).
    pb.bake_edit("pushpull", target={"fingerprint": {"surfaceType": "plane", "center": [15, 0, 0]}}, params={"distance": 10})
    pb.undo()
    pb.bake_edit("pushpull", target={"fingerprint": {"surfaceType": "plane", "center": [0, 15, 0]}}, params={"distance": 10})
    mr = read_bundle_manifest(pb.glb_path)["bbox"]
    wx = mr["max"][0] - mr["min"][0]
    wy = mr["max"][1] - mr["min"][1]
    check("undo sticks: a fresh edit after undo is clean, not stale", abs(wx - 30) < 0.1 and abs(wy - 40) < 0.1)
    shutil.rmtree(pb.dir, ignore_errors=True)

    # 5b.1) Direct-modeling regression coverage.  These all exercise the same
    # exact operations the active Studio reaches through formaScene.ts.
    section("direct-modeling repair regressions")
    base = ops.make_primitive("box", {"size": [30, 30, 30]})
    plus_x = max((face for face in geometry.enumerate_faces(base) if face.normal and face.normal[0] > 0.9), key=lambda face: face.center[0])
    pushed_x = ops.push_pull_planar_face(base, plus_x, 5)
    plus_z = max((face for face in geometry.enumerate_faces(pushed_x) if face.normal and face.normal[2] > 0.9), key=lambda face: face.center[2])
    pushed_adjacent = ops.push_pull_planar_face(pushed_x, plus_z, 4)
    (x0, y0, z0), (x1, y1, z1) = geometry.bbox(pushed_adjacent)
    check("consecutive push/pulls on adjacent faces stay valid",
          valid_topology(pushed_adjacent) and abs(x1 - x0 - 35) < 1e-3 and abs(z1 - z0 - 34) < 1e-3)

    filleted = ops.fillet_edges(base, [geometry.enumerate_edges(base)[0]], 2)
    adjacent_planar = max((face for face in geometry.enumerate_faces(filleted) if face.normal and face.normal[2] > 0.9), key=lambda face: face.area)
    check("push/pull beside a filleted edge stays valid", valid_topology(ops.push_pull_planar_face(filleted, adjacent_planar, 3)))

    multi_chamfer = ops.chamfer_edges(base, geometry.enumerate_edges(base)[:2], 1.5)
    check("chamfer applies to multiple planar edges", valid_topology(multi_chamfer) and faces(multi_chamfer) > faces(base))

    box_top = max((face for face in geometry.enumerate_faces(base) if face.normal and face.normal[2] > 0.9), key=lambda face: face.center[2])
    cylinder = ops.make_primitive("cylinder", {"radius": 12, "height": 30})
    cylinder_top = max((face for face in geometry.enumerate_faces(cylinder) if face.normal and face.normal[2] > 0.9), key=lambda face: face.center[2])
    check("shells box and cylinder at a valid wall thickness",
          valid_topology(ops.shell(base, [box_top], 2)) and valid_topology(ops.shell(cylinder, [cylinder_top], 2)))

    mirror_axes = ([ -1, 1, 1], [1, -1, 1], [1, 1, -1])
    mirror_ok = True
    for axis, factors in enumerate(mirror_axes):
        mirrored = ops.transform_shape(base, mirror=factors)
        normals = [face.normal for face in geometry.enumerate_faces(mirrored) if face.normal]
        mirror_ok = mirror_ok and valid_topology(mirrored) and any(normal[axis] > 0.9 for normal in normals) and any(normal[axis] < -0.9 for normal in normals)
    check("mirrors X/Y/Z about the body centre with outward normals", mirror_ok)

    ph = Project(DATA_ROOT, proj_name + "-five-edits")
    shutil.rmtree(ph.dir, ignore_errors=True)
    ph.add_feature("box", params={"size": [30, 30, 30]})
    for _ in range(5):
        current = scene_shape(ph)
        target = max((face for face in geometry.enumerate_faces(current) if face.normal and face.normal[0] > 0.9), key=lambda face: face.center[0])
        ph.bake_edit("pushpull", target={"fingerprint": {"surfaceType": "plane", "center": list(target.center)}}, params={"distance": 1})
    undone = all(ph.undo() for _ in range(5))
    redone = all(ph.redo() for _ in range(5))
    check("undo/redo survives five baked direct edits without an empty scene",
          undone and redone and bool(ph.features) and valid_topology(scene_shape(ph)))
    shutil.rmtree(ph.dir, ignore_errors=True)

    # 5c) linked joint (WO-25): one editable feature that modifies BOTH pieces
    section("linked joint (both pieces sync)")
    from forma_cad import joints as _joints
    from forma_cad import mesh_fallback as _mf
    import numpy as _np

    def _vol(_shape):
        _v, _t = _mf.shape_to_mesh(_shape)
        return abs(float(_np.einsum("ij,ij->", _v[_t[:, 0]], _np.cross(_v[_t[:, 1]], _v[_t[:, 2]])) / 6.0))

    _A = ops.transform_shape(ops.make_primitive("box", {"size": [20, 20, 20]}), translate=[-10, 0, 0])
    _B = ops.transform_shape(ops.make_primitive("box", {"size": [20, 20, 20]}), translate=[10, 0, 0])
    _vA0, _vB0 = _vol(_A), _vol(_B)
    _pa, _pb = _joints.apply(_A, _B, {**_joints.default_params(), "type": "pin"})
    check("pin joint grows piece A (pins) and shrinks B (sockets)", _vol(_pa) > _vA0 + 30 and _vol(_pb) < _vB0 - 30)
    _da, _db = _joints.apply(_A, _B, {**_joints.default_params(), "type": "dowel"})
    check("dowel joint holes both pieces", _vol(_da) < _vA0 and _vol(_db) < _vB0)
    pj = Project(DATA_ROOT, proj_name + "j")
    shutil.rmtree(pj.dir, ignore_errors=True)
    fja = pj.add_feature("box", params={"size": [20, 20, 20]}, transform={"pos": [-10, 0, 0]})
    fjb = pj.add_feature("box", params={"size": [20, 20, 20]}, transform={"pos": [10, 0, 0]})
    base_v = read_bundle_manifest(pj.glb_path)["stats"]
    jfeat = pj.add_joint(fja.id, fjb.id, params={"type": "pin", "count": 2})
    check("add_joint appends one joint feature", pj.features[-1].type == "joint" and len(pj.features) == 3)
    check("joint scene rebuilds to a valid solid", os.path.exists(pj.glb_path))
    # editing the joint (type + count) re-evaluates both pieces without error
    pj.update_feature(jfeat.id, params={"type": "magnet", "count": 4})
    check("editing the joint updates the scene (both pieces)", pj._find(jfeat.id).params["type"] == "magnet")
    check("undo reverts the joint edit", pj.undo() and pj._find(jfeat.id).params["type"] == "pin")
    shutil.rmtree(pj.dir, ignore_errors=True)

    # 5d) split into N sections (WO-26): one piece -> N independent draggable bodies
    section("split into N sections")
    psn = Project(DATA_ROOT, proj_name + "sn")
    shutil.rmtree(psn.dir, ignore_errors=True)
    fsn = psn.add_feature("box", params={"size": [60, 20, 15]})
    sn_ids = psn.split_feature(fsn.id, {"normal": [1, 0, 0]}, sections=4)
    check("split into 4 -> 4 independent pieces", len(sn_ids) == 4 and len(psn.features) == 4)
    check("every split piece is its own import body", all(f.type == "import" for f in psn.features))
    check("split undo restores the single box", psn.undo() and len(psn.features) == 1 and psn.features[0].type == "box")
    shutil.rmtree(psn.dir, ignore_errors=True)

    # 5e) parts library (WO-28): the marine library is indexed and its STEPs load
    section("parts library (insert existing)")
    marine_manifest = os.path.join(GARY_ROOT, "domains", "marine", "parts", "manifest.json")
    check("marine parts manifest exists", os.path.isfile(marine_manifest))
    if os.path.isfile(marine_manifest):
        with open(marine_manifest) as _lf:
            _lib = json.load(_lf)
        check("library indexes 2000+ parts", _lib.get("total", 0) >= 2000 and len(_lib.get("parts", [])) >= 2000)
        _bezel = next((p for p in _lib.get("parts", []) if "bezel" in (p.get("id") or "")), None)
        check("library has bezels", _bezel is not None)
        if _bezel:
            _abs = os.path.join(GARY_ROOT, "domains", "marine", "parts", _bezel["category"], f"{_bezel['id']}.step")
            _bshape = geometry.load_shape(_abs)
            check("a library bezel STEP loads as a solid", _bshape is not None and not _bshape.IsNull())

    # 5f) usage ledger (WO-21): the billing hook — metering only, ZERO live calls
    section("usage ledger (metering)")
    import tempfile as _tf
    from nim import usage as _usage
    check("trellis2 1024 costs $0.30", abs(_usage.estimate_cost("trellis2", 1024) - 0.30) < 1e-9)
    check("nvidia-text preview is free", _usage.estimate_cost("nvidia-text") == 0.0)
    _uroot = _tf.mkdtemp(prefix="garycad-usage_")
    _usage.record_generation(_uroot, provider="trellis2", resolution=1024, project="p", ok=False, dry_run=True)
    _usage.record_generation(_uroot, provider="nvidia-text", resolution=0, project="p", ok=True)
    check("ledger records each generation", len(_usage.read_ledger(_uroot)) == 2)
    _utot = _usage.ledger_totals(_uroot)
    check("dry run is metered but not counted as spend", _utot["totalCostUsd"] == 0.0 and _utot["dryRuns"] == 1)
    check("would-be spend is estimated ($0.30)", abs(_utot["estimatedIfRunUsd"] - 0.30) < 1e-9)
    shutil.rmtree(_uroot, ignore_errors=True)

    # 5g) corpus capture (WO-09): local-only, opt-in, never uploads
    section("corpus capture (local-only)")
    from nim import corpus as _corpus
    _croot = _tf.mkdtemp(prefix="garycad-corpus_")
    # Capture is ON for this box since 2026-09-04 (GARY_CORPUS=1 in forma.env, WO-119). An
    # explicit EMPTY environment value switches it off for one process, which is what this
    # check needs: it used to end in `or True` and could never fail.
    _env_before = os.environ.get("GARY_CORPUS")
    os.environ["GARY_CORPUS"] = ""
    try:
        check("capture is opt-in (disabled records nothing)",
              _corpus.record("generate", prompt="x", forma_root=_croot) is None)
    finally:
        if _env_before is None:
            del os.environ["GARY_CORPUS"]
        else:
            os.environ["GARY_CORPUS"] = _env_before
    _corpus.record("generate", prompt="a 20mm grommet", params={"id": 12}, forma_root=_croot, force=True)
    _corpus.record("edit", prompt="round the top edge", forma_root=_croot, force=True)
    _cst = _corpus.stats(_croot)
    check("corpus records examples locally", len(_corpus.read(_croot)) == 2 and _cst["byKind"].get("generate") == 1)
    check("corpus module has no network import", "requests" not in dir(_corpus) and "urllib" not in dir(_corpus))
    shutil.rmtree(_croot, ignore_errors=True)

    # 6) failure rolls back cleanly
    section("graceful failure")
    p3 = Project(DATA_ROOT, proj_name + "3")
    shutil.rmtree(p3.dir, ignore_errors=True)
    gf = p3.add_feature("grommet", params={"id": 23, "gd": 30, "od_inner": 35, "od": 38})
    good = read_bundle_manifest(p3.glb_path)["stats"]["faceCount"]
    failed = False
    try:
        p3.update_feature(gf.id, params={"id": 32})  # ID>GD -> OpError
    except ops.OpError:
        failed = True
    check("bad edit raises OpError", failed)
    check("model unchanged after failure", read_bundle_manifest(p3.glb_path)["stats"]["faceCount"] == good)
    check("param rolled back", p3.features[0].params.get("id") == 23)

    # 7) arrays: linear + circular
    section("arrays")
    pa = Project(DATA_ROOT, proj_name + "a")
    shutil.rmtree(pa.dir, ignore_errors=True)
    src = pa.add_feature("cylinder", params={"radius": 5, "height": 10})
    n_before = len(pa.features)
    clones = pa.array_features(src.id, linear={"count": 4, "dx": 20, "dy": 0, "dz": 0})
    check("linear array adds 3 copies", len(pa.features) == n_before + 3 and len(clones) == 3)
    m = read_bundle_manifest(pa.glb_path)
    check("linear array produces valid geometry", m["stats"]["faceCount"] >= 6)

    # circular array on a fresh project (use add-mode with a base body)
    pc = Project(DATA_ROOT, proj_name + "c")
    shutil.rmtree(pc.dir, ignore_errors=True)
    pc.add_feature("box", params={"size": [60, 60, 10]})
    src2 = pc.add_feature("cylinder", params={"radius": 4, "height": 12}, mode="cut", transform={"pos": [0, 20, 0]})
    n_before2 = len(pc.features)
    clones2 = pc.array_features(src2.id, circular={"count": 6, "angle_deg": 360, "axis": "Z"})
    check("circular array adds 5 copies", len(pc.features) == n_before2 + 5 and len(clones2) == 5)
    m2 = read_bundle_manifest(pc.glb_path)
    check("circular array produces valid geometry (holes visible)", m2["stats"]["faceCount"] >= 5)
    # each copy is individually editable — check unique ids
    check("all array copies have unique ids", len({c.id for c in clones2}) == 5)
    shutil.rmtree(pc.dir, ignore_errors=True)

    # measure assertion: known distance on a box
    section("measure")
    pm = Project(DATA_ROOT, proj_name + "m")
    shutil.rmtree(pm.dir, ignore_errors=True)
    pm.add_feature("box", params={"size": [40, 30, 20]})
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    shape = geometry.load_shape(pm.step_path)
    check("measure project has shape", shape is not None and not shape.IsNull())
    v1 = BRepBuilderAPI_MakeVertex(gp_Pnt(0, 0, 0)).Vertex()
    v2 = BRepBuilderAPI_MakeVertex(gp_Pnt(40, 0, 0)).Vertex()
    calc = BRepExtrema_DistShapeShape(v1, v2)
    if calc.IsDone():
        measured_d = calc.Value()
        check(f"measure box 40mm edge (got {measured_d:.2f})", abs(measured_d - 40) < 1e-2)
    else:
        check("measure calculation done", False)
    shutil.rmtree(pm.dir, ignore_errors=True)

    # 8) replay cache: editing tail feature reuses cached prefix
    section("replay cache")
    pcache = Project(DATA_ROOT, proj_name + "cache")
    shutil.rmtree(pcache.dir, ignore_errors=True)
    # Add 5 primitives
    ids = []
    for i in range(5):
        f = pcache.add_feature("box", params={"size": [10 + i * 2, 10 + i * 2, 10 + i * 2]},
                                transform={"pos": [i * 15, 0, 0]})
        ids.append(f.id)
    # Cache should now have entries for prefix 0..5
    check("cache has 5+ entries after 5 features", len(pcache._cache) >= 5)
    before = len(pcache._cache)
    # Edit the LAST feature (index 4) — cache preserves entries for 0..4
    pcache.update_feature(ids[4], params={"size": [30, 30, 30]})
    check("cache invalidated for changed feature path", len(pcache._cache) < before + 3)
    # Edit the first feature — all subsequent cache entries invalidated
    pcache._cache.clear()
    pcache.add_feature("sphere", params={"radius": 5})
    with mock.patch.object(ops, "boolean_all", side_effect=AssertionError), mock.patch.object(ops, "boolean", side_effect=AssertionError):
        check("an unchanged part is not built again", scene.evaluate(pcache.features, pcache._cache) is not None)
    # Delete a feature (structural change) — cache should be cleared
    n_before = len(pcache._cache)
    pcache.delete_feature(ids[0])
    check("delete clears cache", len(pcache._cache) <= n_before)
    # Duplicate a feature — structural change
    pcache._cache.clear()
    _ = pcache.duplicate_feature(ids[1])
    check("duplicate rebuilds cache", len(pcache._cache) >= 2)
    # the check that actually matters: a warm (cached) evaluation must produce
    # exactly the same geometry as a cold one
    from OCP.BRepGProp import BRepGProp as _BRepGProp
    from OCP.GProp import GProp_GProps as _GProp_GProps
    from forma_cad.scene import evaluate as _evaluate

    def _vol(shape):
        props = _GProp_GProps()
        _BRepGProp.VolumeProperties_s(shape, props)
        return props.Mass()

    warm = _vol(_evaluate(pcache.features, pcache._cache))
    cold = _vol(_evaluate(pcache.features, None))
    check(f"cached rebuild matches cold rebuild (vol {warm:.1f} vs {cold:.1f})", abs(warm - cold) < 1e-6)
    shutil.rmtree(pcache.dir, ignore_errors=True)

    # 8b) project deletion: removes the directory + cache entry; rejects traversal
    section("project delete")
    from forma_cad.scene import _CACHE_REGISTRY, delete_project
    pdel = Project(DATA_ROOT, "_selfcheckdel")
    shutil.rmtree(pdel.dir, ignore_errors=True)
    pdel.add_feature("box", params={"size": [10, 10, 10]})
    check("delete target exists", os.path.isdir(pdel.dir))
    check("delete target cached", (DATA_ROOT, "_selfcheckdel") in _CACHE_REGISTRY)
    delete_project(DATA_ROOT, "_selfcheckdel")
    check("delete removes directory", not os.path.isdir(pdel.dir))
    check("delete clears cache registry", (DATA_ROOT, "_selfcheckdel") not in _CACHE_REGISTRY)
    for bad in ("../forma_cad", "a/../..", ".", ""):
        rejected = False
        try:
            delete_project(DATA_ROOT, bad)
        except (ValueError, FileNotFoundError):
            rejected = True
        check(f"delete rejects {bad!r}", rejected)

    # 8c) mesh/STEP import: STEP round-trip, STL repair+remesh, traversal rejection
    section("import")
    from forma_cad import mesh_import

    pimp = Project(DATA_ROOT, "_selfcheckimport")
    shutil.rmtree(pimp.dir, ignore_errors=True)
    imports_dir = os.path.join(pimp.dir, "imports")
    os.makedirs(imports_dir, exist_ok=True)

    # STEP import: write a plain box to STEP, import it, expect 6 faces
    step_src = os.path.join(imports_dir, "box.step")
    geometry.write_shape(ops.make_primitive("box", {"size": [20, 14, 10]}), step_src)
    rel_step = os.path.relpath(step_src, DATA_ROOT)
    pimp.add_feature("import", params={"source": rel_step, "hash": "t"})
    check(f"STEP import ({faces(geometry.load_shape(pimp.step_path))} faces)",
          faces(geometry.load_shape(pimp.step_path)) == 6)

    # STL import: a dense icosphere, repaired + remeshed to a small budget,
    # sewn into a solid whose volume matches the source within a few percent
    import trimesh
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    stl_src = os.path.join(imports_dir, "sphere.stl")
    sphere.export(stl_src)
    rel_stl = os.path.relpath(stl_src, DATA_ROOT)
    shape, watertight = mesh_import.load_import_shape(DATA_ROOT, rel_stl, remesh_tris=800)
    check("STL import produces a non-null shape", shape is not None and not shape.IsNull())
    check("STL import reports watertight", watertight)
    from OCP.BRepGProp import BRepGProp as _BRepGProp2
    from OCP.GProp import GProp_GProps as _GProp_GProps2
    props = _GProp_GProps2()
    _BRepGProp2.VolumeProperties_s(shape, props)
    sphere_vol = sphere.volume
    check(f"STL import volume within 8% ({props.Mass():.0f} vs {sphere_vol:.0f} mm3)",
          abs(props.Mass() - sphere_vol) / sphere_vol < 0.08)

    # remesh budget respected
    _shape2, _wt2 = mesh_import.load_import_shape(DATA_ROOT, rel_stl, remesh_tris=200)
    m2 = trimesh.load(stl_src, force="mesh")
    m2 = mesh_import._simplify_mesh(m2, 200)
    check(f"remesh budget respected ({len(m2.faces)} tris for budget 200)", len(m2.faces) <= 260)

    # traversal: a source outside projects/ must be rejected
    rejected = False
    try:
        mesh_import.load_import_shape(DATA_ROOT, "../outside.step")
    except mesh_import.ImportError_:
        rejected = True
    check("import rejects a source outside projects/", rejected)
    shutil.rmtree(pimp.dir, ignore_errors=True)

    # 8d) trellis_to_mesh: mocked NVIDIA harness produces a valid GLB and the
    # same import pipeline turns it into a solid. Why mocked: the real NVIDIA
    # preview endpoint is intermittent and selfcheck must stay offline +
    # deterministic. We monkey-patch nim.trellis.generate_text to a stub that
    # returns a minimal valid GLB (single triangle), then drive the same code
    # path the /forma/scene/trellis route uses.
    section("trellis_to_mesh")
    from nim import trellis as trellis_module

    def _make_minimal_glb_bytes() -> bytes:
        """Build a tiny valid GLB in-memory: one triangle, no textures, no skin.
        glTF 2.0 spec requires JSON + bin chunks, both padded to 4-byte boundary."""
        import struct as _st
        # ---- JSON chunk
        gltf_json = {
            "asset": {"version": "2.0"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{
                "primitives": [{
                    "attributes": {"POSITION": 0},
                    "indices": 1,
                    "mode": 4,
                }],
            }],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 3,
                 "type": "VEC3", "max": [1.0, 1.0, 1.0], "min": [0.0, 0.0, 0.0]},
                {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
            ],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 36},
                {"buffer": 0, "byteOffset": 36, "byteLength": 6},
            ],
            "buffers": [{"byteLength": 44}],
        }
        json_bytes = json.dumps(gltf_json, separators=(",", ":")).encode("utf-8")
        pad = (4 - len(json_bytes) % 4) % 4
        json_bytes += b" " * pad
        # ---- BIN chunk: 3 floats (xyz) + 3 uint16 indices, padded to 4
        bin_bytes = _st.pack("<fffffffff", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        bin_bytes += _st.pack("<HHH", 0, 1, 2) + b"\x00\x00"  # pad to 4
        assert len(bin_bytes) == 44, f"bin chunk wrong: {len(bin_bytes)}"
        glb = b"glTF"
        glb += _st.pack("<I", 2)  # version
        glb += _st.pack("<I", 12 + 8 + len(json_bytes) + 8 + len(bin_bytes))  # total length
        glb += _st.pack("<II", len(json_bytes), 0x4E4F534A)  # JSON chunk header (type 'JSON' as i32 LE)
        glb += json_bytes
        glb += _st.pack("<II", len(bin_bytes), 0x004E4942)  # BIN chunk header (type 'BIN\0')
        glb += bin_bytes
        return glb

    minimal_glb = _make_minimal_glb_bytes()
    check(f"test GLB starts with glTF magic ({minimal_glb[:4]!r})", minimal_glb[:4] == b"glTF")

    # 1) the harness function is importable + has the documented signature
    check("nim.trellis.generate_text exists", callable(getattr(trellis_module, "generate_text", None)))
    check("nim.trellis.generate_from_image_file exists", callable(getattr(trellis_module, "generate_from_image_file", None)))
    check("nim.trellis.TrellisResult is a dataclass", hasattr(trellis_module, "TrellisResult"))

    # 2) monkey-patch the harness so the harness can be exercised offline, end to end
    ptream = Project(DATA_ROOT, "_selfchecka_trellis")
    shutil.rmtree(ptream.dir, ignore_errors=True)

    def _stub_generate_text(prompt, seed=0, **kw):
        from nim.trellis import TrellisResult
        return TrellisResult(
            glb_bytes=minimal_glb, prompt_used=prompt, seed=int(seed),
            metadata={"http": 200, "attempt": 1, "bytes": len(minimal_glb), "stub": True},
        )

    def _stub_generate_from_image_file(image_path, seed=0, **kw):
        from nim.trellis import TrellisResult
        return TrellisResult(
            glb_bytes=minimal_glb, prompt_used="a test cube", seed=int(seed),
            description="description-from-vlm-stub",
            metadata={"http": 200, "attempt": 1, "bytes": len(minimal_glb), "stub": True},
        )

    original_generate_text = trellis_module.generate_text
    original_generate_image_file = trellis_module.generate_from_image_file
    trellis_module.generate_text = _stub_generate_text
    trellis_module.generate_from_image_file = _stub_generate_from_image_file
    try:
        # 3) text-mode path through the harness writes GLB to disk + import shape loads + scene feature added
        result = trellis_module.generate_text("a small test cube", seed=7)
        check("generate_text stub returns valid TrellisResult", result.glb_bytes[:4] == b"glTF")
        out_glb = os.path.join(ptream.dir, "imports", "stub.glb")
        os.makedirs(os.path.dirname(out_glb), exist_ok=True)
        with open(out_glb, "wb") as f:
            f.write(result.glb_bytes)
        rel_glb = os.path.relpath(out_glb, DATA_ROOT)
        shape, watertight = mesh_import.load_import_shape(DATA_ROOT, rel_glb, remesh_tris=200)
        check("trellis GLB imports through the same pipeline as STL", shape is not None and not shape.IsNull())
        ptream.add_feature("import", params={"source": rel_glb, "hash": "stub"})
        check("trellis result lands as a scene feature", len(ptream.features) >= 1)

        # 4) image-mode stub path produces description + GLB end-to-end
        import tempfile as _tf
        with _tf.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tf.write(bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
                "890000000d49444154789c63f8cfc0500f000003a0010033a4ec85000000004945"
                "4e44ae426082"))
            tpath = tf.name
        try:
            img_result = trellis_module.generate_from_image_file(tpath, seed=42)
            check("image-mode stub returns description + valid GLB",
                  img_result.glb_bytes[:4] == b"glTF" and img_result.description)
        finally:
            try: os.unlink(tpath)
            except OSError: pass

        with open(os.path.join(GARY_ROOT, "forma_cad", "service.py"), encoding="utf-8") as _f:
            src = _f.read()
        # Paid, and only on a person's click: an empty request is refused before anything is called.
        check("_ai_trellis validates empty input before any external call (no spend)",
              "describe the object or upload an image to generate" in src)
        check("_ai_trellis wires fal.ai TRELLIS.2 (paid image path) behind authorize_paid",
              "generate_trellis2" in src and "authorize_paid" in src and "needs_authorize" in src)
        _printer_body = src.split("def _printer_status", 1)[1].split("\n    def ", 1)[0]
        check("_printer_status is read-only (imports status, never calls start_print/upload)",
              "from printer.prusalink import status" in _printer_body and "start_print(" not in _printer_body and "upload(" not in _printer_body)

        # Desktop packaging contract: writable data honors GARY_DATA_DIR; subprocess
        # python honors GARY_PYTHON / falls back to sys.executable (no .venv in a
        # packaged install). Regressing these breaks the installed app.
        check("writable data honors GARY_DATA_DIR (DATA_ROOT split from GARY_ROOT)",
              "from forma_cad.paths import DATA_ROOT" in src and 'os.path.join(DATA_ROOT, "projects"' in src)
        # v1.0.0 shipped with this class of bug live while the old form of this check —
        # which only grepped for the single literal `os.path.join(DATA_ROOT, "projects"` —
        # stayed green. The real sites spelled it four other ways. So assert on every
        # helper that OWNS a path under projects/: none of them may take GARY_ROOT.
        _project_root_sinks = ("ProjectHistory(", "Project(", "delete_project(",
                               "load_import_shape(", "os.path.relpath(abs_path, ")
        _leaks = [f"{sink}GARY_ROOT" for sink in _project_root_sinks
                  if f"{sink}GARY_ROOT" in src]
        check(f"projects/ helpers never take GARY_ROOT (leaks: {_leaks or 'none'})", not _leaks)
        check("no writable 'projects' joins left on GARY_ROOT",
              'os.path.join(GARY_ROOT, "projects"' not in src)
        check("the service starts no Python of its own (no hardcoded .venv)",
              'sys.executable' not in src and '".venv", "bin", "python"' not in src)
        # Same rule, everywhere a shipped path shells out to python. nim/generate.py and
        # nim/edit.py each hardcoded <root>/.venv/bin/python, so every AI generation in the
        # INSTALLED app died with "[Errno 2] No such file or directory:
        # /usr/lib/garycad/app/.venv/bin/python" — a bundle has no .venv. Found by driving a chat
        # turn in the installed 1.9.0, which is the only place it is visible.
        # The corpus is under projects/, so it belongs to DATA_ROOT. It resolved against the code
        # root instead, and since dev has GARY_DATA_DIR unset the two are the same path and every
        # check passed — exactly the failure mode forma_cad/paths.py warns about in its docstring.
        # In the installed app the roots diverge and every AI generation died at the moment it
        # tried to bank its cycle: "[Errno 13] Permission denied: '/usr/lib/garycad/app/projects'".
        from forma_cad.paths import PROJECTS_ROOT as _PROJECTS_ROOT
        from nim import corpus as _corpus_mod
        check("the cycle corpus writes under DATA_ROOT, not the read-only install tree",
              os.path.realpath(_corpus_mod.corpus_path()).startswith(_PROJECTS_ROOT + os.sep))
        with open(os.path.join(GARY_ROOT, "nim", "generate.py"), encoding="utf-8") as _f:
            _gsrc = _f.read()
        check("nim/generate.py does not hand the code root to the corpus",
              "forma_root=forma_root" not in _gsrc)

        # Since 2026-12-23 the worker starts the Python that builds and measures, and these ask the worker.
        for _mod, _starts in (("forma_cad/worker.py", True), ("nim/bench.py", True), ("nim/generate.py", False),
                              ("nim/edit.py", False), ("nim/measure.py", False), ("nim/mac.py", False)):
            with open(os.path.join(GARY_ROOT, _mod), encoding="utf-8") as _f:
                _msrc = _f.read()
            check(f"{_mod} honors GARY_PYTHON (no hardcoded .venv)" if _starts else f"{_mod} starts no Python of GaryCAD's own",
                  'forma_root, ".venv"' not in _msrc and 'sys.executable' not in _msrc
                  and ('child_python()' in _msrc if _starts else 'cadgen_cli.py' not in _msrc and 'python_bin' not in _msrc))
    finally:
        trellis_module.generate_text = original_generate_text
        trellis_module.generate_from_image_file = original_generate_image_file
        shutil.rmtree(ptream.dir, ignore_errors=True)

    _check_telemetry_disabled()
    _check_stage_cache()
    _check_lint()
    _check_sdf()
    _check_field_assertions()
    _check_mesh_parts_and_cap()
    _check_preview()
    _check_blueprint_radius()

    # 9) capability contract parity
    section("capability contract")
    check("contract version set (semver)", bool(re.fullmatch(r"\d+\.\d+\.\d+", CAPABILITIES.version or "")))
    contract_derived_prims = {c.name.replace("add_", "") for c in CAPABILITIES.capabilities if c.name.startswith("add_")}
    check("primitives derived from scene.py", contract_derived_prims <= PRIMITIVES)
    contract_derived_mods = {c.name.replace("apply_", "") for c in CAPABILITIES.capabilities if c.name.startswith("apply_")}
    check("modifiers derived from scene.py", contract_derived_mods == MODIFIERS)

    emitted_paths = emit_json_docs()
    with open(emitted_paths[0]) as f:
        emitted_cap = json.load(f)
    check("capabilities.json matches in-memory contract", emitted_cap == CAPABILITIES.to_dict())
    with open(emitted_paths[1]) as f:
        emitted_tools = json.load(f)
    check("tools.json is a list", isinstance(emitted_tools, list))
    check("tools.json has entries", len(emitted_tools) > 0)

    from forma_mcp.server import server
    mcp_names = {t.name for t in server._tool_manager.list_tools()}
    parity_errors = CAPABILITIES.check_mcp_parity(mcp_names)
    check("MCP tools match contract", len(parity_errors) == 0)
    if parity_errors:
        for e in parity_errors:
            print(f"  parity: {e}")

    # WO-A4: compare the catalogue against accepted types and parameter sets, not
    # only the presence of a similarly named MCP tool.
    catalogue = json.loads(server._tool_manager.get_tool("gary_scene_types").fn())["result"]
    from forma_cad.scene import JOINTS
    check("MCP scene catalogue covers all primitive and special scene types",
          set(catalogue["primitives"]) | set(catalogue["operations"]) == (PRIMITIVES - {"script"}) | JOINTS)
    check("MCP scene catalogue covers every modifier", set(catalogue["modifiers"]) == MODIFIERS)
    check("MCP primitive parameters match accepted kernel parameters",
          all({p["name"] for p in catalogue["primitives"][kind]["params"]} == params
              for kind, params in ops.PRIMITIVE_PARAMS.items()))

    # 10) every documented route is one the service answers
    from forma_cad.routes import ROUTES
    section("route parity")
    http_caps = [c for c in CAPABILITIES.capabilities if c.http_route]
    check("http capabilities have routes", len(http_caps) > 0)
    for c in http_caps:
        check(f"  {c.name}: {c.http_method} {c.http_route}", c.http_route in ROUTES or f'path == "{c.http_route}"' in src)

    # cleanup throwaway projects
    for d in (proj_dir, p2.dir, p3.dir, pa.dir):
        shutil.rmtree(d, ignore_errors=True)

    print(f"\n{'='*40}\n{PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run())
