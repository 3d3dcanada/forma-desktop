"""Build, inspect, export and draw a part from the command line, in a process of its own.

    gen <generator.py> --write <out.step>
    inspect refs <file.step> --facts --planes      inspect diff <old.step> <new.step>
    export <generator.py|file.step> [--stl [path]] [--3mf [path]] [--glb [path]]
    snapshot --input <file.step> --output <file.png> [--camera iso] [--display solid]

A generator is plain build123d with a gen_step(), or one function marked `@model`. Run by absolute
path from any project.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
from pathlib import Path
import sys

if not __package__:
    # Run as a file, Python looks for modules in forma_cad/ itself, where a script's `import ops`
    # would find ours. Its place is the folder above.
    sys.path[0] = str(Path(__file__).resolve().parents[1])
    __package__ = "forma_cad"

from . import errors  # noqa: E402 - the package applies the privacy policy before anything else


def generate(source: Path, output: Path) -> dict:
    """Build a generator and write its exact STEP. Returns what it measures."""
    from . import worker

    source, output = source.resolve(), output.resolve()
    if not source.is_file():
        raise errors.InputError(f"generator not found: {source}")
    with contextlib.chdir(os.getcwd()):      # the build moves to the script's folder
        built = worker.build(source.read_text(encoding="utf-8"), None, str(source.parent), source.name, str(output))
    return built["measured"]


def inspect_step(path: Path) -> dict:
    """Measure the saved document, without importing neighboring generators."""
    from build123d import GeomType, import_step

    from .occt import tight

    path = path.resolve()
    shape = import_step(str(path))
    if shape.wrapped is None or shape.wrapped.IsNull():
        raise ValueError(f"STEP has no geometry: {path}")
    values = tight(shape.wrapped)
    lower, upper = list(values[:3]), list(values[3:])
    size = [hi - lo for lo, hi in zip(lower, upper)]
    measured = {"size": size, "bbox_min": lower, "bbox_max": upper,
                "volume": float(shape.volume)}
    faces, edges, vertices, solids = shape.faces(), shape.edges(), shape.vertices(), shape.solids()
    summary = {"kind": "assembly" if len(solids) > 1 else "part", "faceCount": len(faces),
               "edgeCount": len(edges), "vertexCount": len(vertices), "solidCount": len(solids)}
    facts = {**measured, "bbox": {"min": lower, "max": upper},
             "center": [(lo + hi) / 2 for lo, hi in zip(lower, upper)],
             "diag": math.dist(lower, upper), "area": float(shape.area)}
    planes = []
    for ordinal, face in enumerate(faces, 1):
        if face.geom_type != GeomType.PLANE:
            continue
        center, normal = list(face.center()), list(face.normal_at())
        planes.append({"selector": f"f{ordinal}", "origin": center, "normal": normal,
                       "area": float(face.area),
                       "planeOffset": sum(a * b for a, b in zip(center, normal))})
    token = {"line": 1, "token": str(path), "cadPath": str(path.with_suffix("")),
             "stepPath": str(path), "summary": summary, "entryFacts": facts,
             "planes": planes, "selections": [], "warnings": []}
    return {"ok": True, "tokens": [token], "measured": measured, "errors": []}


def inspect_diff(left: Path, right: Path) -> dict:
    lhs = inspect_step(left)["tokens"][0]
    rhs = inspect_step(right)["tokens"][0]
    a, b = lhs["entryFacts"], rhs["entryFacts"]
    counts = {key: rhs["summary"][key] - lhs["summary"][key]
              for key in ("faceCount", "edgeCount", "vertexCount", "solidCount")}
    # Counts alone miss moving a hole. Compare the actual solids in both
    # directions as well, so equal bbox/volume does not mean equal geometry.
    from build123d import import_step
    old, new = import_step(str(left)), import_step(str(right))
    removed, added = old.cut(new), new.cut(old)
    difference_volume = sum(abs(float(part.volume)) for part in (removed, added))
    return {"ok": True, "left": lhs, "right": rhs, "diff": {
        "hasPrevious": True, "kindChanged": lhs["summary"]["kind"] != rhs["summary"]["kind"],
        "topologyChanged": any(counts.values()), "geometryChanged": difference_volume > 1e-6,
        "bboxChanged": a["bbox"] != b["bbox"], "countDelta": counts,
        "sizeDelta": [y - x for x, y in zip(a["size"], b["size"])],
        "centerDelta": [y - x for x, y in zip(a["center"], b["center"])],
        "volumeDelta": b["volume"] - a["volume"], "symmetricDifferenceVolume": difference_volume,
        "leftMajorPlanes": lhs["planes"], "rightMajorPlanes": rhs["planes"]}}


def export_mesh(target: Path, outputs: dict) -> dict:
    from . import exchange, step_in

    target = target.resolve()
    if target.suffix.lower() == ".py":
        step = target.parent / "STEP" / (target.stem + ".step")
        generate(target, step)
        target = step
    exports = []
    for name, value in outputs.items():
        if value is None:
            continue
        destination = Path(value).resolve() if value else target.with_suffix("." + name)
        parts = [{**part, "name": part["name"] or target.stem} for part in step_in.parts(str(target), here=True)]
        exports.append({"format": name, "path": exchange.write(parts, name, str(destination))})
    if not exports:
        raise ValueError("choose at least one of --stl, --3mf, --glb")
    return {"ok": True, "outputs": exports}


def snapshot(source: str, output: str, *, camera="iso", display="solid", dark=False, width=900, height=700) -> dict:
    """A picture of the part, drawn by GaryCAD itself: no browser and no display."""
    from forma_mcp.picture import render_file
    return {"ok": True, **render_file(source, os.path.abspath(output), camera=camera, display=display, dark=dark,
                                      size=(width, height))}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__)
    verbs = parser.add_subparsers(dest="verb", required=True)
    gen = verbs.add_parser("gen")
    gen.add_argument("source", type=Path)
    gen.add_argument("--write", "-o", type=Path, required=True)
    inspect = verbs.add_parser("inspect")
    inspect.add_argument("operation", choices=("refs", "diff"))
    inspect.add_argument("paths", type=Path, nargs="+")
    inspect.add_argument("--facts", action="store_true")
    inspect.add_argument("--planes", action="store_true")
    export = verbs.add_parser("export")
    export.add_argument("target", type=Path)
    for fmt in ("stl", "3mf", "glb"):
        export.add_argument("--" + fmt, nargs="?", const="")
    snap = verbs.add_parser("snapshot")
    snap.add_argument("--input", required=True)
    snap.add_argument("--output", required=True)
    snap.add_argument("--camera", default="iso")
    snap.add_argument("--display", default="solid")
    snap.add_argument("--dark", action="store_true")
    snap.add_argument("--width", type=int, default=900)
    snap.add_argument("--height", type=int, default=700)
    parsed = parser.parse_args(args)
    if parsed.verb == "gen":
        payload = {"ok": True, "measured": generate(parsed.source, parsed.write)}
    elif parsed.verb == "inspect":
        expected = 2 if parsed.operation == "diff" else 1
        if len(parsed.paths) != expected:
            raise ValueError(f"{parsed.operation} expects {expected} STEP path(s)")
        payload = inspect_diff(*parsed.paths) if expected == 2 else inspect_step(parsed.paths[0])
    elif parsed.verb == "export":
        payload = export_mesh(parsed.target, {fmt: getattr(parsed, fmt) for fmt in ("stl", "3mf", "glb")})
    else:
        payload = snapshot(parsed.input, parsed.output, camera=parsed.camera, display=parsed.display,
                           dark=parsed.dark, width=parsed.width, height=parsed.height)
    print(json.dumps(payload, default=str))
    return 0 if payload.get("ok", True) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        where = f"line {exc.line}: " if getattr(exc, "line", None) else ""
        print(" ".join(f"{type(exc).__name__}: {where}{exc}".splitlines()), file=sys.stderr)
        raise SystemExit(1)
