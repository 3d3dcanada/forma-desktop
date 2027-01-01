"""External benchmarks for GaryCAD's generate loop (WO-131).

`nim/eval.py` runs 25 house prompts and scores pass/fail on a valid STEP. That says nothing
about how GaryCAD compares to anyone else. Two public sets do:

**CADGenBench** (`huggingface/cadgenbench`, Apache-2.0; data ODC-BY) is the only public
benchmark whose reference baseline writes **build123d** and exports STEP — GaryCAD's direct peer.
81 fixtures: 49 generation (an engineering drawing → a STEP) and 32 editing. The ground truth
is private and scoring happens on the leaderboard Space, so what runs locally is the half that
needs no GT: **CAD validity and the topology facts**, through cadgenbench's own
`cadgenbench.common.validity.analyze_step`, plus GaryCAD's `measure` and `lint`. Nothing is
submitted; that is a person's decision, per submission.

**CAD-Coder** (110K text → CadQuery → 3D triplets) gives a reference program per description.
GaryCAD writes build123d from the same description, both are executed — the reference in its own
venv, because `cadquery` must not go into GaryCAD's — and the two solids are compared by Chamfer
distance on surface samples. Its card says Apache-2.0 but it is synthesised from Text2CAD
(CC-BY-NC-SA-4.0), so it is **reference only and ships in nothing**.

    python -m nim.eval --bench cadgenbench [--limit N] [--provider P] [--model M]
    python -m nim.eval --bench cadcoder-sample 20 [--provider P]
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time

from forma_cad.paths import child_python

DATASETS = os.path.expanduser("~/Desktop/FORMA/datasets")
CADGENBENCH_SRC = os.path.join(DATASETS, "cadgenbench", "src")
CADGENBENCH_DATA = os.path.join(DATASETS, "cadgenbench-data")
CADCODER = os.path.join(DATASETS, "cad-coder")
CQ_PYTHON = os.path.join(DATASETS, ".venv-cq", "bin", "python")
RESULTS = os.path.join(DATASETS, "results")


# --------------------------------------------------------------------------- shared scoring


def cadgenbench_validity(step_path: str) -> dict:
    """CADGenBench's own validity + topology facts, with no ground truth needed.

    Imported from the clone rather than installed: the package pulls scipy, open3d and pyvista,
    none of which belong in GaryCAD's venv (they would pin numpy under build123d). The validity
    path needs only OCP, which is already here — verified 2026-09-06."""
    if CADGENBENCH_SRC not in sys.path:
        sys.path.insert(0, CADGENBENCH_SRC)
    try:
        from cadgenbench.common.validity import analyze_step
    except ImportError as e:
        return {"error": f"cadgenbench not on disk at {CADGENBENCH_SRC}: {e}"}
    try:
        a = analyze_step(step_path)
        v, m = a.validation, a.measurements
        return {
            "is_valid": bool(v.is_valid),
            "is_watertight": bool(v.is_watertight),
            "solid_count": m.solid_count,
            "shell_count": m.shell_count,
            "face_count": m.face_count,
            "volume": round(m.volume, 2),
            "bbox": [round(m.bounding_box.size_x, 2), round(m.bounding_box.size_y, 2),
                     round(m.bounding_box.size_z, 2)],
            "topology_errors": list(v.topology_errors[:10]),
        }
    except Exception as e:  # noqa: BLE001 — an unscoreable candidate is a fact, not a crash
        return {"error": str(e)}


def _results_path(name: str, provider: str) -> str:
    os.makedirs(RESULTS, exist_ok=True)
    return os.path.join(RESULTS, f"{time.strftime('%Y-%m-%d')}-{name}-{provider}.json")


MAX_IMAGE_BYTES = 150_000
MAX_IMAGE_EDGE = 1536


def _data_url(png_path: str, max_bytes: int = MAX_IMAGE_BYTES) -> str:
    """A drawing, small enough to go inline.

    CADGenBench's fixtures are 3072 x 2118 PNGs of about 800 KB, which is 1.1 MB of base64 in
    the request body. NVIDIA's vision endpoint takes inline images only up to ~180 KB — over
    that the call has to go through their assets API — and the symptom is not an error, it is a
    request that hangs until the 600 s client timeout and then retries twice. Measured
    2026-09-06: a run of five fixtures produced not one generated file in 23 minutes.

    A line drawing loses nothing at 1536 px on the long edge, and JPEG at that size is an order
    of magnitude under the limit."""
    import base64
    import io

    from PIL import Image

    with open(png_path, "rb") as fh:
        raw = fh.read()
    if len(raw) <= max_bytes:
        return "data:image/png;base64," + base64.b64encode(raw).decode()

    im = Image.open(io.BytesIO(raw))
    if im.mode in ("RGBA", "LA", "P"):
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.convert("RGBA").split()[-1] if im.mode != "P" else None)
        im = flat
    im = im.convert("RGB")
    for edge in (MAX_IMAGE_EDGE, 1024, 768):
        scaled = im.copy()
        scaled.thumbnail((edge, edge), Image.LANCZOS)
        for quality in (88, 75, 60):
            buf = io.BytesIO()
            scaled.save(buf, format="JPEG", quality=quality, optimize=True)
            if buf.tell() <= max_bytes:
                return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# --------------------------------------------------------------------------- CADGenBench


def load_cadgenbench(limit: int | None = None, task: str = "generation") -> list[dict]:
    """The fixtures, as {id, dir, description, input_type, task}. Generation fixtures carry a
    drawing (`input.png`); editing fixtures carry an `input.step`."""
    import yaml

    out = []
    if not os.path.isdir(CADGENBENCH_DATA):
        return out
    for name in sorted(os.listdir(CADGENBENCH_DATA)):
        d = os.path.join(CADGENBENCH_DATA, name)
        spec = os.path.join(d, "description.yaml")
        if not os.path.isfile(spec):
            continue
        with open(spec) as fh:
            meta = yaml.safe_load(fh) or {}
        kind = meta.get("task_type") or ("editing" if meta.get("input_type") == "text+step"
                                         else "generation")
        if task and kind != task:
            continue
        out.append({"id": name, "dir": d, "description": (meta.get("description") or "").strip(),
                    "input_type": meta.get("input_type"), "task": kind,
                    "input_files": meta.get("input_files") or []})
    return out[:limit] if limit else out


def run_cadgenbench(forma_root: str, provider: str | None, model: str | None,
                    limit: int | None = None) -> dict:
    """The 49 generation fixtures through GaryCAD's DRAWING path.

    The board's step 3 said to run them through the description path. Read one: every
    generation fixture's description is the same sentence, "Reproduce the geometry as
    accurately as possible from the drawing." The part is entirely in `input.png`, so the
    description path would be scoring GaryCAD on a prompt that contains no part. GaryCAD already
    has the drawing path (`generate_from_drawing`, WO-73) and that is what this uses."""
    from forma_cad import lint

    from . import client, measure
    from .generate import generate_from_drawing
    from .models import DEFAULT_VISION_MODEL

    fixtures = load_cadgenbench(limit=limit)
    if not fixtures:
        return {"error": f"no fixtures under {CADGENBENCH_DATA}"}

    project_dir = os.path.join(forma_root, "projects", "_bench_cadgenbench")
    os.makedirs(project_dir, exist_ok=True)
    rows = []
    for i, fx in enumerate(fixtures, 1):
        png = os.path.join(fx["dir"], "input.png")
        filename = f"cgb_{fx['id']}.py"
        before = client.token_snapshot()
        started = time.time()
        row: dict = {"id": fx["id"], "task": fx["task"]}
        try:
            result = generate_from_drawing(
                image_data_url=_data_url(png), notes=fx["description"],
                project_dir=project_dir, filename=filename,
                model_name=model or DEFAULT_VISION_MODEL, provider=provider,
                source="cadgenbench")
            row.update(ok=bool(result.get("ok")), attempts=result.get("attempts"),
                       provider=result.get("provider"),
                       errors=result.get("errors"))
            step = result.get("step_path") or os.path.join(project_dir, "STEP",
                                                           f"cgb_{fx['id']}.step")
            if os.path.exists(step):
                row["validity"] = cadgenbench_validity(step)
                row["measured"] = measure.measure_step(step)
                try:
                    row["lint"] = lint.lint_file(step, floor=None, samples=400)["findings"]
                except Exception as e:  # noqa: BLE001
                    row["lint"] = [{"kind": "lint_error", "note": str(e)}]
        except Exception as e:  # noqa: BLE001 — one bad fixture must not end the run
            row.update(ok=False, errors=[f"{type(e).__name__}: {e}"])
        row["seconds"] = round(time.time() - started, 1)
        row["tokens"] = client.tokens_since(before)
        rows.append(row)
        valid = (row.get("validity") or {}).get("is_valid")
        print(f"  [{'PASS' if valid else 'FAIL'}] {fx['id']} attempts={row.get('attempts')} "
              f"{row['seconds']:5.1f}s tokens={row['tokens']['total']} "
              f"valid={valid} {(row.get('errors') or [''])[0][:60]}", flush=True)

    valid_n = sum(1 for r in rows if (r.get("validity") or {}).get("is_valid"))
    report = {
        "bench": "cadgenbench", "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "provider": provider or "default", "model": model or "vision",
        "fixtures": len(rows), "valid": valid_n,
        "validity_rate": round(valid_n / len(rows), 4) if rows else 0.0,
        "seconds": round(sum(r["seconds"] for r in rows), 1),
        "tokens": {k: sum(r["tokens"][k] for r in rows) for k in
                   ("calls", "prompt", "completion", "total")},
        "note": ("CAD validity and topology facts only. The CAD Score needs the private ground "
                 "truth and is computed on the leaderboard Space; nothing here was submitted."),
        "results": rows,
    }
    path = _results_path("cadgenbench", provider or "default")
    with open(path, "w") as fh:
        json.dump(report, fh, indent=2)
    report["path"] = path
    return report


# --------------------------------------------------------------------------- CAD-Coder


_CQ_RUN = r'''
import json, sys, traceback
code, out_stl = sys.argv[1], sys.argv[2]
ns = {}
try:
    with open(code) as fh:
        src = fh.read()
    exec(compile(src, code, "exec"), ns)
except Exception:
    print(json.dumps({"error": traceback.format_exc().strip().splitlines()[-1]})); raise SystemExit(0)
import cadquery as cq
shape = None
for name in ("r", "result", "solid", "part"):
    v = ns.get(name)
    if isinstance(v, cq.Workplane) or isinstance(v, cq.Shape):
        shape = v
if shape is None:
    print(json.dumps({"error": "no cadquery Workplane bound to r/result/solid/part"})); raise SystemExit(0)
try:
    cq.exporters.export(shape, out_stl)
    val = shape.val() if isinstance(shape, cq.Workplane) else shape
    print(json.dumps({"volume": float(val.Volume())}))
except Exception:
    print(json.dumps({"error": traceback.format_exc().strip().splitlines()[-1]}))
'''


def _chamfer(a_stl: str, b_stl: str, samples: int = 2000, seed: int = 0) -> float | None:
    """Symmetric Chamfer distance between two meshes, on `samples` surface points each.

    numpy only. `scipy` is not in this venv and is not going into it: 2,000 x 2,000 pairwise
    distances is a 32 MB float64 block, which argmin handles directly."""
    import numpy as np
    import trimesh

    try:
        a = trimesh.load(a_stl, force="mesh", process=False)
        b = trimesh.load(b_stl, force="mesh", process=False)
        if len(a.faces) == 0 or len(b.faces) == 0:
            return None
        rng = np.random.default_rng(seed)
        pa = a.sample(samples) if hasattr(a, "sample") else None
        pb = b.sample(samples)
        if pa is None:
            return None
        d = np.linalg.norm(pa[:, None, :] - pb[None, :, :], axis=2)
        return float(0.5 * (d.min(axis=1).mean() + d.min(axis=0).mean()))
    except Exception:  # noqa: BLE001
        return None


def run_cadcoder_sample(forma_root: str, n: int, provider: str | None, model: str | None,
                        seed: int = 0) -> dict:
    """N random validation rows: GaryCAD's build123d against CAD-Coder's reference CadQuery."""
    from . import client, measure
    from .generate import generate_from_description

    path = os.path.join(CADCODER, "cad_data_validation.json")
    if not os.path.isfile(path):
        return {"error": f"CAD-Coder validation set not on disk at {path}"}
    if not os.path.isfile(CQ_PYTHON):
        return {"error": f"the CadQuery venv is missing: {CQ_PYTHON}. "
                         f"python3 -m venv {DATASETS}/.venv-cq && "
                         f"{DATASETS}/.venv-cq/bin/pip install cadquery"}

    with open(path) as fh:
        rows_all = json.load(fh)
    rng = random.Random(seed)
    picked = rng.sample(range(len(rows_all)), min(n, len(rows_all)))
    project_dir = os.path.join(forma_root, "projects", "_bench_cadcoder")
    os.makedirs(project_dir, exist_ok=True)
    work = os.path.join(project_dir, "_ref")
    os.makedirs(work, exist_ok=True)

    out = []
    for k, idx in enumerate(picked, 1):
        msgs = rows_all[idx]["messages"]
        prompt = next(m["content"] for m in msgs if m["role"] == "user")
        reference = next(m["content"] for m in msgs if m["role"] == "assistant")
        description = prompt.split(":", 1)[-1].strip()
        row: dict = {"index": idx}

        ref_py = os.path.join(work, f"ref_{idx}.py")
        ref_stl = os.path.join(work, f"ref_{idx}.stl")
        with open(ref_py, "w") as fh:
            fh.write(reference)
        try:
            proc = subprocess.run([CQ_PYTHON, "-c", _CQ_RUN, ref_py, ref_stl],
                                  capture_output=True, text=True, timeout=180)
            ref_info = json.loads((proc.stdout.strip().splitlines() or ["{}"])[-1])
        except Exception as e:  # noqa: BLE001
            ref_info = {"error": str(e)}
        row["reference"] = ref_info
        if "error" in ref_info:
            out.append(row)
            print(f"  [{k}/{len(picked)}] {idx}: reference did not execute "
                  f"({ref_info['error'][:60]})", flush=True)
            continue

        before = client.token_snapshot()
        started = time.time()
        try:
            # source="cadcoder": every corpus row this writes is tagged, and the pairs export
            # holds it back — CAD-Coder is Text2CAD-derived and ships in nothing (WO-138).
            result = generate_from_description(
                description=description, project_dir=project_dir,
                filename=f"cc_{idx}.py", forma_root=forma_root,
                model_name=model, provider=provider, source="cadcoder")
            row.update(ok=bool(result.get("ok")), attempts=result.get("attempts"))
            step = result.get("step_path")
            if step and os.path.exists(step):
                row["measured"] = measure.measure_step(step)
                cand_stl = os.path.splitext(step)[0] + ".stl"
                subprocess.run([child_python(), "-c",
                                "from build123d import *;import sys;"
                                "export_stl(import_step(sys.argv[1]), sys.argv[2])",
                                step, cand_stl], capture_output=True, timeout=180)
                row["chamfer"] = _chamfer(cand_stl, ref_stl)
        except Exception as e:  # noqa: BLE001
            row.update(ok=False, errors=[f"{type(e).__name__}: {e}"])
        row["seconds"] = round(time.time() - started, 1)
        row["tokens"] = client.tokens_since(before)
        out.append(row)
        print(f"  [{k}/{len(picked)}] {idx}: ok={row.get('ok')} chamfer={row.get('chamfer')} "
              f"{row['seconds']:5.1f}s", flush=True)

    scored = [r["chamfer"] for r in out if r.get("chamfer") is not None]
    passed = sum(1 for r in out if r.get("ok"))
    report = {
        "bench": "cadcoder-sample", "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "provider": provider or "default", "model": model or "default",
        "sampled": len(out), "seed": seed,
        "built": passed, "pass_rate": round(passed / len(out), 4) if out else 0.0,
        "scored": len(scored),
        "mean_chamfer": round(sum(scored) / len(scored), 4) if scored else None,
        "note": ("CAD-Coder is Text2CAD-derived (CC-BY-NC-SA-4.0). Reference only: nothing "
                 "trained or shipped from it. Its units are DeepCAD-normalised, not mm, so "
                 "the Chamfer figure is in those units."),
        "results": out,
    }
    path_out = _results_path("cadcoder", provider or "default")
    with open(path_out, "w") as fh:
        json.dump(report, fh, indent=2)
    report["path"] = path_out
    return report
