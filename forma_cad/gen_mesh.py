"""A mesh part is a part (WO-129).

A mesh could only enter GaryCAD by being decimated to 6,000 triangles and sewn into a B-rep
(`forma_cad/mesh_import.py::load_stl_shape`). One generated mountain is 99,320 triangles;
hand-decimated to 30,000 it still would not sew closed, so on 2026-09-05 the one asset the whole
job was about could not be brought into the tool the job was being done in.

So a part that IS a mesh stays a mesh. A source file that defines `gen_mesh()` returning a
`manifold3d.Manifold` or a `trimesh.Trimesh` is run here, written as a binary STL, and then
measured, round-tripped, linted, held to its `expected`, rendered and recorded like any other
part. There is no STEP and no blueprint for it, and the response says so in one line rather than
pretending. The studio's own import path (decimate to 6,000 and sew for a viewport proxy) is not
touched — that is for showing a mesh on screen, and it is still how a mesh part is shown live.

The vendored gen CLI is not touched either: it builds B-reps, and this is not one.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_RUN_SNIPPET = r'''
import importlib.util, json, sys
sys.path.insert(0, sys.argv[1])
py_path, stl_path = sys.argv[2], sys.argv[3]
spec = importlib.util.spec_from_file_location("_gen_mesh_module", py_path)
mod = importlib.util.module_from_spec(spec)
sys.modules["_gen_mesh_module"] = mod
spec.loader.exec_module(mod)
if not hasattr(mod, "gen_mesh"):
    raise SystemExit("the source defines no gen_mesh()")

import numpy as np
import trimesh
from forma_cad import meshcheck

value = mod.gen_mesh()
if type(value).__module__.startswith("manifold3d"):
    m = value.to_mesh()
    mesh = trimesh.Trimesh(vertices=np.asarray(m.vert_properties, dtype=np.float64),
                           faces=np.asarray(m.tri_verts, dtype=np.int64), process=False)
elif isinstance(value, trimesh.Trimesh):
    mesh = value
else:
    raise SystemExit(f"gen_mesh() returned {type(value).__module__}.{type(value).__name__}; "
                     "it must return a manifold3d.Manifold or a trimesh.Trimesh")

mesh.export(stl_path, file_type="stl")            # binary, Z-up as built
# The facts come from the mesh as WRITTEN and read back, merged the way a slicer merges it —
# not from the in-memory object, which can be watertight when the file is not.
back, rt = meshcheck.round_trip(mesh, "the mesh part", raise_on_broken=False)
bounds = np.asarray(back.bounds, dtype=float)
print(json.dumps({
    "size": [round(float(v), 4) for v in (bounds[1] - bounds[0])],
    "bbox_min": [round(float(v), 4) for v in bounds[0]],
    "bbox_max": [round(float(v), 4) for v in bounds[1]],
    "volume": round(float(abs(back.volume)), 3),
    "area": round(float(back.area), 3),
    "triangles": int(len(back.faces)),
    "watertight": bool(back.is_watertight),
    "islands": int(len(back.split(only_watertight=False))),
    "round_trip": rt,
}))
'''


def run_gen_mesh(python_bin: str, py_path: str, stl_path: str, timeout_s: int = 120,
                 forma_root: str | None = None) -> tuple[dict | None, str]:
    """Run a source file's `gen_mesh()` and write its STL. Returns (facts, error).

    In a subprocess for the same reason every other kernel call is: a mesh boolean can take the
    interpreter down and a build must never take the loop with it."""
    os.makedirs(os.path.dirname(stl_path), exist_ok=True)
    try:
        result = subprocess.run(
            [python_bin, "-c", _RUN_SNIPPET, forma_root or _ROOT, py_path, stl_path],
            capture_output=True, text=True, timeout=timeout_s,
            cwd=os.path.dirname(py_path) or None,
        )
    except subprocess.TimeoutExpired:
        return None, (f"gen_mesh exceeded {timeout_s} s (timeout_s={timeout_s}); "
                      f"raise timeout_s for big parts")
    except OSError as e:
        return None, str(e)
    if result.returncode != 0:
        return None, (result.stderr.strip() or result.stdout.strip() or "gen_mesh failed")
    for line in reversed(result.stdout.strip().splitlines()):
        if line.strip().startswith("{"):
            try:
                return json.loads(line), ""
            except json.JSONDecodeError:
                break
    return None, "gen_mesh produced no measurement"


def is_mesh_source(code: str) -> bool:
    """A source that defines `gen_mesh()` and not `gen_step()` is a mesh part."""
    return "def gen_mesh" in (code or "") and "def gen_step" not in (code or "")


if __name__ == "__main__":  # pragma: no cover - a hand hook for debugging one source
    facts, err = run_gen_mesh(sys.executable, sys.argv[1], sys.argv[2],
                              int(sys.argv[3]) if len(sys.argv) > 3 else 120)
    print(json.dumps(facts if facts else {"error": err}, indent=2))
