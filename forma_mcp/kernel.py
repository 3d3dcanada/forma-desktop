"""CAD work that runs in the warm process: build, measure, inspect, compare, draw.

Every function takes and returns plain JSON values. The server reaches them through
`forma_mcp.warm.call("forma_mcp.kernel:<name>", ...)`.
"""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import runpy
import sys


def as_shape(value):
    """Whatever a part function returned, as one build123d shape with something in it."""
    from build123d import BuildPart, Compound, Shape
    if isinstance(value, BuildPart):
        value = value.part
    elif isinstance(value, (list, tuple)):          # ShapeList is a list too
        parts = [as_shape(item) for item in value]
        value = parts[0] if len(parts) == 1 else Compound(children=parts)
    if not isinstance(value, Shape):
        raise ValueError(f"the part function returned {type(value).__name__}, not a build123d part")
    if value.wrapped is None or value.wrapped.IsNull() or not value.faces():
        raise ValueError("the part is empty: no solid is left")
    return value


def _forget_modules(folder: str):
    """The process stays alive between builds, so a changed params.py beside a part must be read again."""
    folder = os.path.realpath(folder) + os.sep
    for name, module in list(sys.modules.items()):
        origin = getattr(module, "__file__", None)
        if origin and os.path.realpath(origin).startswith(folder):
            del sys.modules[name]


def build_file(source: str, step: str) -> dict:
    """Run a generator that defines gen_step() and write its STEP."""
    from build123d import export_step
    from .explain import code_error
    from .limits import guard
    code = open(source, encoding="utf-8").read()
    folder, printed = os.path.dirname(source), io.StringIO()
    path = list(sys.path)
    sys.path.insert(0, folder)
    try:
        with redirect_stdout(printed), redirect_stderr(printed), guard():
            generate = runpy.run_path(source).get("gen_step")
            if not callable(generate):
                raise ValueError("generator must define callable gen_step()")
            shape = as_shape(generate())
    except (Exception, SystemExit) as error:  # noqa: BLE001 - agent code may raise anything
        raise code_error(error, code, source) from None
    finally:
        sys.path[:] = path
        _forget_modules(folder)
    os.makedirs(os.path.dirname(step), exist_ok=True)
    if not export_step(shape, step):
        raise RuntimeError("the kernel could not write the STEP file")
    return {"step": step, "printed": printed.getvalue()[-2000:]}


def build_mesh(source: str, stl: str) -> dict:
    """A generator that defines gen_mesh() and returns a mesh (WO-129). Writes a binary STL and
    answers with facts read back from that file, merged the way a slicer merges it."""
    import numpy as np
    import trimesh
    from forma_cad import meshcheck
    from .explain import code_error
    from .limits import guard
    code, folder, path = open(source, encoding="utf-8").read(), os.path.dirname(source), list(sys.path)
    sys.path.insert(0, folder)
    try:
        with redirect_stdout(io.StringIO()), guard():
            generate = runpy.run_path(source).get("gen_mesh")
            if not callable(generate):
                raise ValueError("the source defines no gen_mesh()")
            value = generate()
            if type(value).__module__.startswith("manifold3d"):
                raw = value.to_mesh()
                value = trimesh.Trimesh(vertices=np.asarray(raw.vert_properties, dtype=np.float64),
                                        faces=np.asarray(raw.tri_verts, dtype=np.int64), process=False)
            elif not isinstance(value, trimesh.Trimesh):
                raise ValueError(f"gen_mesh() returned {type(value).__name__}; it must return a "
                                 "manifold3d.Manifold or a trimesh.Trimesh")
    except (Exception, SystemExit) as error:  # noqa: BLE001 - agent code may raise anything
        raise code_error(error, code, source) from None
    finally:
        sys.path[:] = path
        _forget_modules(folder)
    os.makedirs(os.path.dirname(stl), exist_ok=True)
    value.export(stl, file_type="stl")
    back, round_trip = meshcheck.round_trip(value, "the mesh part", raise_on_broken=False)
    low, high = np.asarray(back.bounds, dtype=float)
    return {"size": [round(float(v), 4) for v in high - low],
            "bbox_min": [round(float(v), 4) for v in low], "bbox_max": [round(float(v), 4) for v in high],
            "volume": round(float(abs(back.volume)), 3), "area": round(float(back.area), 3),
            "triangles": len(back.faces), "watertight": bool(back.is_watertight),
            "islands": len(back.split(only_watertight=False)), "round_trip": round_trip}


def measure(path: str) -> dict | None:
    """Size and volume of a STEP or mesh file."""
    from forma_cad.contract import measure_mesh, measure_shape
    if path.lower().endswith((".step", ".stp")):
        from forma_cad.geometry import load_shape
        return measure_shape(load_shape(path))
    from forma_cad.lint import load_any
    return measure_mesh(load_any(path)[1])


def mesh_facts(path: str) -> dict:
    from forma_cad.contract import measure_mesh
    from forma_cad.lint import load_any
    mesh = load_any(path)[1]
    return {**measure_mesh(mesh), "kind": "mesh", "area": round(float(mesh.area), 3),
            "triangles": len(mesh.faces), "watertight": bool(mesh.is_watertight),
            "islands": len(mesh.split(only_watertight=False))}


def measure_fields(path: str, want: dict) -> dict:
    """Relief and wall thickness, only when a target asks for them."""
    from forma_cad import lint
    mesh, out = lint.load_any(path)[1], {}
    if "relief" in want:
        out["relief"] = lint.relief(mesh, want["relief"].get("face", "+Y"), window=want["relief"].get("window"))
    if "min_wall" in want:
        wall = want["min_wall"]
        out["min_wall"] = lint.min_wall(mesh, around=wall.get("around"), dia=wall.get("dia", 20.0))
    return out


def min_wall(path: str, around=None, dia: float = 20.0, samples: int = 2000) -> dict:
    from forma_cad import lint
    return lint.min_wall(lint.load_any(path)[1], around=around, dia=dia, samples=samples)


def inspect(path: str) -> dict:
    from pathlib import Path
    from forma_cad.cadgen_cli import inspect_step
    return _short(inspect_step(Path(path)))


def diff(left: str, right: str) -> dict:
    from pathlib import Path
    from forma_cad.cadgen_cli import inspect_diff
    out = _short(inspect_diff(Path(left), Path(right)))
    # A plane that is on both sides says nothing about the difference.
    sides = [out[side] for side in ("left", "right") if isinstance(out.get(side), dict)]
    if len(sides) == 2 and all("planes" in side for side in sides):
        look = [{json.dumps({k: v for k, v in p.items() if k != "selector"}) for p in side["planes"]} for side in sides]
        for side, other in zip(sides, reversed(look)):
            side["planes"] = [p for p in side["planes"] if json.dumps({k: v for k, v in p.items() if k != "selector"}) not in other]
    return out


def _short(value):
    """Lengths to a tenth of a micron: the digits after that are noise from the kernel."""
    if isinstance(value, float):
        return round(value, 4) + 0.0
    if isinstance(value, dict):
        return {k: _short(v) for k, v in value.items()}
    return [_short(v) for v in value] if isinstance(value, list) else value


def export_mesh(step: str, stl: str) -> str:
    from build123d import export_stl, import_step
    if not export_stl(import_step(step), stl):
        raise RuntimeError("the mesh could not be written")
    return stl


def blueprint(arguments: list[str]) -> str:
    """The drawing package, with the arguments its command line takes. Returns what it printed."""
    from forma_cad.paths import GARY_ROOT
    folder = os.path.join(GARY_ROOT, "overlay", "blueprint", "scripts")
    if folder not in sys.path:
        sys.path.append(folder)
    from blueprint.__main__ import main
    from .pdf import use_our_font
    use_our_font()              # first: the title block measures its words with it
    out, argv = io.StringIO(), sys.argv
    sys.argv = ["blueprint", *arguments]
    try:
        with redirect_stdout(out), redirect_stderr(out):
            main()
    except SystemExit as stop:
        if stop.code not in (0, None):
            lines = [line for line in out.getvalue().splitlines() if line.strip()]
            raise RuntimeError(lines[-1] if lines else f"drawing failed ({stop.code})") from None
    finally:
        sys.argv = argv
    return out.getvalue().strip()
