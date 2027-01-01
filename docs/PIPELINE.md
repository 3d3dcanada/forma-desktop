# GaryCAD pipeline — from a shape to a printed part and a drawing

How a part flows through GaryCAD, end to end. Everything runs locally from `.venv/`; the Studio
frontend talks to the `forma_cad` HTTP service on `:4193`.

## 1. Model → scene → STEP (the source of truth)
- A **project** is an ordered list of **features** (`forma_cad/scene.py`), persisted in
  `projects/<name>/scene.json`. Features are primitives (box/cylinder/sketch/…), `import` bodies,
  `group`s, and linked `joint`s.
- `scene.evaluate(features)` replays them into one OpenCASCADE `TopoDS_Shape`, written to
  `projects/<name>/STEP/<name>.step` — the **authoritative B-rep**. A GLB (`.<name>.step.glb`) +
  a topology manifest are regenerated from it for the viewer (`forma_cad/regen.py`).
- **Direct edits bake** (`scene.bake_edit`, WO-23/27): push/pull, fillet, chamfer, shell mutate the
  B-rep and write a **content-addressed** baked STEP under `imports/` (hash of the geometry), so
  undo is safe and never serves stale geometry.
- **Joints** (`forma_cad/joints.py`, WO-25) are live: editing one card re-applies pin/dowel/magnet
  mating geometry to both pieces.

## 2. Inputs
- **Import** an STL/STEP (`POST /forma/scene/import`, `forma_cad/mesh_import.py`): repaired,
  simplified to a triangle budget, sewn into a solid, added as an editable `import` feature.
- **Parts library** (`GET /forma/library`, WO-28): the 2,295 part manifest under
  `domains/marine/parts/`. Inserting
  one copies its STEP through the same import path → editable body.
- **Text/AI → shape** (`nim/`, `POST /forma/generate`): NVIDIA NIM / Ollama codegen with a
  validate→run→inspect→repair loop.
- **Image → 3D** (`POST /forma/scene/trellis`, WO-21): NVIDIA-hosted TRELLIS (text detour) today;
  paid fal.ai TRELLIS.2 is metered but gated (`nim/usage.py`, `GET /forma/usage`).

## 3. Print pipeline
- **Checks** (`POST /forma/check`, `forma_cad/checks.py`): walls, overhang, room on the printer, fit and
  interference answer at once from the shape (`printcheck.py` for one body). `slice` runs PrusaSlicer as a job.
  The printers and their sizes are in `forma_cad/printers.py`.
- **Export**: `POST /forma/export` → STEP (B-rep), STL (mesh, for a slicer), or 3MF.
- **Printer** (optional, `overlay/printer/`): PrusaLink slice/upload/print to a real Prusa.

## 4. Blueprint pipeline (STEP → DXF/PDF)
- `GET /forma/blueprint?project=…` → `_handle_blueprint` shells `python -m blueprint`
  (`overlay/blueprint/scripts/`) with `PYTHONPATH` pinned to that package.
- It runs **HLR (hidden-line removal)** on the project STEP to produce orthographic views
  (front/top/right/iso), lays them on an ASME sheet, and writes `DXF/<project>_blueprint.dxf` +
  `.pdf`; `pdftoppm` renders a PNG preview.
- **Faceted-mesh guard (WO-18):** HLR chokes on a heavily-faceted STEP (a mesh sewn into thousands
  of tiny faces). Before drafting, the service counts faces; if `> 1500` it returns a friendly
  `too_faceted` message ("simplify it first") instead of grinding for the 120 s subprocess timeout.
  So: **draw clean B-reps; simplify imported meshes first.**
- Sheets are browsable via `GET /forma/blueprints` and `/forma/blueprint/preview`.

## Gotchas
- `StlAPI_Writer` needs `BRepMesh_IncrementalMesh(...).Perform()` first. Display budget ≤ 2500 tris.
- Booleans on non-watertight imports fail by design (baked STEPs are watertight → fine).
- The eval worker has a 25 s cap; a stuck OCCT call still consumes CPU until it finishes.
- Two interpreter layers: repo `.venv/bin/python` (overlay) vs `.venv/skills/<skill>/bin/python`.
