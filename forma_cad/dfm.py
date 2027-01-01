"""Local manufacturing facts for FDM, sheet metal, CNC and injection molding.

`ok` means the requested measurements ran, not that a shop can make the part.
Upstream's MIT dfm skill provides guided sheet/CNC reviews and one molding
measurement CLI. Its checklists remain explicit unverified requirements here.
All geometry is in mm; mesh-only facts are approximations, never certifications.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

from . import lint, printcheck
from .cadgen_privacy import privacy_env
from .paths import GARY_ROOT

PROCESSES = ("fdm", "sheet_metal", "cnc", "injection_molding")
_EXTENSIONS = {".step", ".stp", ".stl", ".3mf", ".obj", ".ply", ".glb"}
BED_TOLERANCE_MM = 0.01
MESH_TOLERANCE_MM = 0.05

_REVIEWS = {
    "sheet_metal": [
        "Constant sheet thickness and matched inner/outer surfaces require feature review.",
        "Inside bend radii, angles, flanges, reliefs and hole-to-bend distances require feature review.",
        "Alloy, temper, stock thickness and shop bend/tooling limits are unspecified.",
        "Flat-pattern unfolding, bend allowance/K-factor, bend order and tooling access are unverified.",
    ],
    "cnc": [
        "Pocket corners, hole depth/diameter and cutter reach require feature review.",
        "Material, stock, milling/turning axes, cutters and tolerances are unspecified.",
        "Holder clearance, tool access, fixtures and setup counts are unverified.",
        "Thread callouts, drill-tip clearance and runout require drawing and shop review.",
    ],
    "injection_molding": [
        "Pull is provisionally +Z; confirm tooling orientation and parting line before comparing draft.",
        "Resin, texture and tooling limits are unspecified; measured draft is not a molding approval.",
        "Side actions, ejection, shrinkage, filling, cooling and sealed-void walls are unverified.",
    ],
}


def _load(path):
    """Load once and retain exact STEP volume beside mesh-derived process facts."""
    import trimesh

    shape = None
    if Path(path).suffix.lower() in {".step", ".stp"}:
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from . import geometry, mesh_fallback, occt

        shape = geometry.load_shape(path)
        bodies = geometry.connected_solids(shape)
        verts, faces = mesh_fallback.shape_to_mesh(shape, tol=MESH_TOLERANCE_MM)
        mesh = trimesh.Trimesh(verts, faces, process=False)
        # BRepBndLib.Add uses tessellation deflection as padding after meshing.
        # Measure analytic extrema so a 2 mm sheet does not become 2.044 mm.
        coordinates = occt.tight(shape)
        low, high = coordinates[:3], coordinates[3:]
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        volume = float(props.Mass())
        source = "STEP B-rep (OCCT); process checks use tessellation"
    else:
        bodies, mesh = lint.load_any(path)
        mesh = mesh.copy()
        mesh.merge_vertices()
        if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
            raise ValueError("input contains no mesh triangles")
        low, high = mesh.bounds
        volume = float(mesh.volume) if mesh.is_volume else None
        source = "mesh approximation; input coordinates assumed mm"
    if len(mesh.faces) == 0 or not np.isfinite(mesh.vertices).all():
        raise ValueError("input has empty or non-finite geometry")
    measured = {
        "size": [round(float(b - a), 6) for a, b in zip(low, high)],
        "bbox_min": [round(float(x), 6) for x in low],
        "bbox_max": [round(float(x), 6) for x in high],
        "volume": round(volume, 6) if volume is not None else None,
        "units": "mm", "volume_units": "mm3", "source": source,
    }
    if volume is None:
        measured["volume_unavailable_reason"] = "mesh is not a consistently oriented closed volume"
    return bodies, mesh, shape, measured


def _wall(mesh, process):
    facts = lint.min_wall(mesh, samples=2000)
    p05 = facts.get("p05")
    out = {
        "status": "measured" if p05 is not None else "unverified",
        "min_mm": facts.get("min"), "p05_mm": p05,
        "median_mm": facts.get("median"), "samples": facts.get("samples", 0),
        "hit_bbox_mm": facts.get("hit_bbox"),
        "method": "inward normal rays at sampled facet centers; thin features can be missed",
    }
    if process == "fdm":
        out["limit_mm"] = printcheck.WALL_MIN_MM
        out["limit_source"] = "GaryCAD FDM supported-wall screening value; printcheck.WALL_MIN_MM"
        if p05 is not None and p05 < printcheck.WALL_MIN_MM:
            out["status"] = "review"
    return out


def _first_layer(mesh):
    """Actual planar bed contact at Z=0, without silently dropping a floating part."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    faces = np.asarray(mesh.triangles)
    on_bed = (np.max(np.abs(faces[:, :, 2]), axis=1) <= BED_TOLERANCE_MM)
    on_bed &= mesh.face_normals[:, 2] < -0.9999
    polygons = [Polygon(tri[:, :2]) for tri in faces[on_bed]]
    area = float(unary_union(polygons).area) if polygons else 0.0
    return {
        "status": "measured" if area > 0 and mesh.bounds[0, 2] >= -BED_TOLERANCE_MM else "review",
        "area_mm2": round(area, 6), "bed_z_mm": 0.0,
        "part_min_z_mm": round(float(mesh.bounds[0, 2]), 6),
        "tolerance_mm": BED_TOLERANCE_MM,
        "method": "union of downward planar facets at Z=0; no automatic bed translation",
        "note": "Curved point/line contact and first-layer extrusion width require slicer review.",
    }


def _overhangs(mesh):
    # Preserve the existing printcheck fields and angle convention, but exempt
    # only the actual bed. printcheck otherwise uses the part minimum as its bed.
    report = printcheck.overhang_report(mesh.vertices, mesh.faces, bed_exempt=0)
    normals = np.asarray(mesh.face_normals)
    angles = np.degrees(np.arcsin(np.clip(-normals[:, 2], 0, 1)))
    above_bed = mesh.triangles_center[:, 2] > BED_TOLERANCE_MM
    unsupported = (normals[:, 2] < 0) & (angles > printcheck.OVERHANG_MAX_DEG) & above_bed
    area = float(mesh.area_faces[unsupported].sum())
    report.update({
        "pass": not bool(unsupported.any()), "needsSupport": bool(unsupported.any()),
        "worstOverhangDeg": round(float(angles[unsupported].max()), 3) if unsupported.any() else 0.0,
        "overhangAreaMm2": round(area, 6),
        "overhangPct": round(100 * area / mesh.area, 3) if mesh.area else 0,
        "unsupportedFacets": int(unsupported.sum()), "bedExemptMm": BED_TOLERANCE_MM,
        "status": "review" if unsupported.any() else "measured", "bedZMm": 0,
        "angleConvention": "degrees from vertical; horizontal underside = 90",
    })
    return report


def _bridges(mesh):
    """Sample underside chords and establish material anchors at both ends.

    Two rectangle axes and five offsets per axis cover simple planar bridges.
    An unanchored underside is retained as unverified, never called a bridge.
    This is geometric span evidence; a slicer's bridge direction can differ.
    """
    from shapely import affinity
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union

    triangles = np.asarray(mesh.triangles)
    horizontal = (mesh.face_normals[:, 2] < -0.99999)
    horizontal &= triangles[:, :, 2].min(axis=1) > BED_TOLERANCE_MM
    by_height = {}
    for tri in triangles[horizontal]:
        by_height.setdefault(round(float(tri[:, 2].mean()), 5), []).append(Polygon(tri[:, :2]))
    candidates, unverified = [], 0.0
    for z, facets in by_height.items():
        surface = unary_union(facets)
        polygons = [surface] if surface.geom_type == "Polygon" else list(surface.geoms)
        for polygon in polygons:
            rectangle = np.asarray(polygon.minimum_rotated_rectangle.exterior.coords)[:4]
            directions = [rectangle[1] - rectangle[0], rectangle[2] - rectangle[1]]
            best = None
            for direction in directions:
                length = float(np.linalg.norm(direction))
                if length < 1e-9:
                    continue
                angle = float(np.arctan2(direction[1], direction[0]))
                cosine, sine = np.cos(angle), np.sin(angle)
                # Rotate into candidate extrusion direction, scan across it,
                # then transform endpoints back to the actual part coordinate frame.
                local = affinity.rotate(polygon, -angle, origin=(0, 0), use_radians=True)
                xmin, ymin, xmax, ymax = local.bounds
                samples = []
                every_chord_supported = True
                for fraction in (.1, .3, .5, .7, .9):
                    y = ymin + fraction * (ymax - ymin)
                    intersection = local.intersection(LineString([(xmin - 1, y), (xmax + 1, y)]))
                    lines = [intersection] if intersection.geom_type == "LineString" else list(getattr(intersection, "geoms", []))
                    for line in lines:
                        if line.geom_type != "LineString" or line.length < 1e-6:
                            continue
                        coords = np.asarray(line.coords)
                        start, end = coords[np.argmin(coords[:, 0])], coords[np.argmax(coords[:, 0])]
                        step = min(0.01, float(line.length) / 100)
                        anchor_local = np.array([[start[0] - step, y], [end[0] + step, y]])
                        anchors = np.column_stack((anchor_local[:, 0] * cosine - anchor_local[:, 1] * sine,
                                                   anchor_local[:, 0] * sine + anchor_local[:, 1] * cosine,
                                                   [z - step, z - step]))
                        supported = bool(np.all(mesh.contains(anchors))) if mesh.is_volume else False
                        every_chord_supported &= supported
                        if supported:
                            samples.append(round(float(line.length), 6))
                if samples and every_chord_supported:
                    candidate = {"span_mm": max(samples), "sampled_spans_mm": samples,
                                 "direction_xy": [round(float(cosine), 6), round(float(sine), 6)],
                                 "z_mm": z, "underside_area_mm2": round(float(polygon.area), 6)}
                    if best is None or candidate["span_mm"] < best["span_mm"]:
                        best = candidate
            if best:
                candidates.append(best)
            else:
                unverified += float(polygon.area)
    return {
        "status": "review" if candidates or unverified else "measured",
        "max_span_mm": max((c["span_mm"] for c in candidates), default=0.0),
        "candidates": candidates, "unverified_underside_area_mm2": round(unverified, 6),
        "method": "horizontal underside chords; both ends anchored in material; two axes, five offsets each",
        "note": "Sampled planar spans only. Sloped/curved bridges, filament limits and toolpaths require slicer review.",
    }


def _analytic_faces(shape):
    if shape is None:
        return {"status": "unverified", "reason": "analytic faces require a STEP input"}
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from .geometry import enumerate_faces

    faces = enumerate_faces(shape)
    cylinders = []
    for face in faces:
        if face.surface_type == "cylinder":
            cylinder = BRepAdaptor_Surface(face.face).Cylinder()
            cylinders.append({"face": face.ordinal, "radius_mm": round(cylinder.Radius(), 6),
                              "area_mm2": round(face.area, 6),
                              "center_mm": [round(v, 6) for v in face.center]})
    return {"status": "measured", "face_count": len(faces),
            "planar_faces": sum(f.surface_type == "plane" for f in faces),
            "cylindrical_faces": cylinders,
            "note": "Cylinders are not automatically classified as holes, bends or cutter-accessible features."}


def _mold_facts(mesh):
    tool = Path(GARY_ROOT) / "overlay/upstream_tools/mold_tool.py"
    with tempfile.TemporaryDirectory(prefix="garycad-mold-") as tmp:
        path = Path(tmp) / "part.stl"
        mesh.export(path)
        result = subprocess.run(
            [sys.executable, str(tool), "measure", str(path), "--pull", "z", "--units", "mm"],
            capture_output=True, text=True, timeout=180,
            env=privacy_env(),
        )
    if result.returncode not in (0, 2):
        raise RuntimeError(f"molding measurement failed: {(result.stderr or result.stdout).strip()[-400:]}")
    facts = json.loads(result.stdout)
    if not isinstance(facts, dict):
        raise ValueError("molding analyzer did not return a JSON object")
    # Exit 2 means incomplete facts even if a future CLI forgets its partial flag.
    if result.returncode == 2:
        facts["partial"] = True
    facts.pop("file", None)  # Do not advertise a deleted temporary STL as the input.
    return facts


def review(path: str, process: str = "fdm") -> dict:
    """Review a local STEP/mesh in mm. Missing checks remain explicitly unverified."""
    result = {"ok": False, "error": None, "measured": None, "process": process,
              "checks": {}, "review_status": "review_required",
              "coverage": {"performed": [], "unverified": [], "notes": ""}}
    try:
        if not isinstance(process, str):
            raise ValueError("process must be one of: " + ", ".join(PROCESSES))
        process = process.lower().strip().replace("-", "_").replace(" ", "_")
        result["process"] = process
        if process not in PROCESSES:
            raise ValueError("process must be one of: " + ", ".join(PROCESSES))
        if not isinstance(path, str) or not path:
            raise ValueError("path must name a local STEP or mesh file")
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise ValueError(f"file not found: {source}")
        if source.suffix.lower() not in _EXTENSIONS:
            raise ValueError("supported inputs: " + ", ".join(sorted(_EXTENSIONS)))
        result["path"] = str(source)
        bodies, mesh, shape, measured = _load(str(source))
        result["measured"] = measured
        checks = result["checks"]
        checks["geometry"] = {"status": "measured", "bodies": len(bodies),
                              "triangles": len(mesh.faces), "watertight": bool(mesh.is_watertight),
                              "mesh_tolerance_mm": MESH_TOLERANCE_MM if shape is not None else None}
        checks["min_wall"] = _wall(mesh, process)
        coverage = result["coverage"]
        if process == "fdm":
            checks["geometry_lint"] = {"status": "measured", "findings": lint.lint_bodies(bodies, min_wall_mm=0)}
            checks["overhangs"] = _overhangs(mesh)
            checks["bridges"] = _bridges(mesh)
            checks["first_layer_contact"] = _first_layer(mesh)
            coverage["unverified"] = ["Slicer toolpaths, material-dependent bridge limits and bed adhesion.",
                                      "Walls outside sampled facets and nonplanar bridge surfaces."]
        else:
            checks["analytic_faces"] = _analytic_faces(shape)
            coverage["unverified"] = list(_REVIEWS[process])
            reference = process.replace("_", "-")
            result["reference"] = f"skills/cad/references/manufacturing-{reference}.md"
            if process == "injection_molding":
                facts = _mold_facts(mesh)
                result["molding"] = facts
                result["pull"] = {"axis": "+Z", "confirmed": False}
                for name in ("draft", "undercuts", "projection"):
                    checks[name] = facts.get(name, {"status": "unverified", "reason": "analyzer omitted this section"})
                if facts.get("partial"):
                    result["partial"] = True
                    result["error"] = "molding measurements incomplete: " + ", ".join(facts.get("partial_sections", ["unknown section"]))
            else:
                coverage["notes"] = "Upstream has no automatic geometry analyzer for this process; measured facts support its guided checklist."
        coverage["performed"] = list(checks)
        if checks["min_wall"]["status"] == "unverified":
            coverage["unverified"].append("Wall thickness had no valid ray samples.")
        result["ok"] = result["error"] is None
    except Exception as exc:  # One explicit error contract at the process boundary.
        result["error"] = str(exc).splitlines()[0] or type(exc).__name__
    return result
