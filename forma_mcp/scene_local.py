"""The scene tools of the full profile: one body built from shapes and edits, in the project's document.

These calls name no body, so they work on the first body that is drawn, and make it when there is none.
"""
from __future__ import annotations

_MAX_FACES_IN_REPLY = 64


def apply(project: str, operation: str, body: dict) -> dict:
    """One operation (add, update, delete, undo, redo, or state to change nothing), then the facts."""
    from forma_cad import lint
    from .store import Store
    store = Store(project)
    drawn = next((b for b in store.document.bodies if b["kind"] == "features"), None)
    found = error = None
    try:
        if operation == "add":
            given = {k: v for k, v in body.items() if v not in (None, {}, "") or k == "params"}
            if drawn is None:
                store.send([{"op": "body.add", "args": {"name": project, "feature": given}}], "")
            else:
                # Lint the incoming shape before the boolean (WO-126, WO-139).
                found = lint.lint_incoming(store.step_file(), body["type"], body["params"], body["transform"], body["mode"])
                store.send([{"op": "feature.add", "body": drawn["id"], "args": given}], "")
        elif operation == "update":
            store.send([{"op": "feature.update", "body": _need(drawn), "args": one} for one in body["updates"]], "")
        elif operation == "delete":
            alone = len(drawn["features"]) == 1 and drawn["features"][0]["id"] == body["id"] if drawn else False
            store.send([{"op": "body.delete", "body": drawn["id"], "args": {}} if alone else
                        {"op": "feature.delete", "body": _need(drawn), "args": {"id": body["id"]}}], "")
        elif operation in ("undo", "redo"):
            store.send([{"op": operation, "args": {}}], "")
    except (RuntimeError, ValueError) as problem:       # OpError and its kinds are RuntimeErrors
        error = f"{problem}. {problem.hint}" if getattr(problem, "hint", None) else str(problem)
    if operation != "state":
        store.adopt_own()
    reply = _reply(store, error)
    if found:
        reply["lint"] = found
    return reply


def _need(drawn: dict | None) -> str:
    from forma_cad.errors import InputError
    if drawn is None:
        raise InputError("this project has no drawn part yet", hint="Start with gary_scene_add.")
    return drawn["id"]


def _reply(store, error: str | None) -> dict:
    from nim.measure import check_expected
    from .kernel import measure
    document = store.document
    drawn = next((b for b in document.bodies if b["kind"] == "features"), None)
    entry = document.entry(drawn) if drawn else {"faces": [], "edges": []}
    step = store.step_file()
    measured = measure(step) if step else None
    if document.bodies:
        error = error or check_expected(measured, None)
    ways = document._ways()
    reply = {
        "ok": error is None, "project": store.project,
        "features": [{k: f.get(k) for k in ("id", "type", "params", "transform", "mode", "name") if f.get(k) not in (None, {}, "")}
                     for f in (drawn or {}).get("features", [])],
        "faces": len(entry["faces"]), "edges": len(entry["edges"]), 
        "bbox": measured and {"min": measured["bbox_min"], "max": measured["bbox_max"]},
        "face_list": [{k: f.get(k) for k in ("id", "surfaceType", "area", "center", "normal") if k in f}
                      for f in entry["faces"][:_MAX_FACES_IN_REPLY]],
        "measured": measured, "step_path": step, "canUndo": ways["canUndo"], "canRedo": ways["canRedo"],
    }
    if error:
        reply["error"] = error
    return reply


def catalogue() -> dict:
    """Every primitive and modifier the scene model builds, with parameters, units and defaults."""
    from forma_cad import capabilities
    catalogue: dict = {"primitives": {}, "modifiers": {}}
    for cap in capabilities._derive_primitive_capabilities():
        kind = cap.name.split("_", 1)[1] if "_" in cap.name else cap.name
        catalogue["primitives"][kind] = {
            "description": cap.description,
            "params": [
                {"name": p.name, "type": p.type, "units": p.units, "default": p.default,
                 "description": p.description, "minimum": p.minimum, "maximum": p.maximum,
                 "required": p.required}
                for p in cap.params if p.name not in ("project", "mode", "transform")
            ],
        }
    # The mesh body (Trellis / Hunyuan / a scan / any STL, OBJ, 3MF, GLB) is a scene feature
    # too: repaired, remeshed to a triangle budget, sewn to a solid, and then booleans apply
    # to it like to any primitive. The HTTP contract gives it its own route, so the derived
    # add_* list skips it; the scene tools take it through gary_scene_add(type="import").
    # Proven 2026-09-04: a cylinder cut on an imported plate removed exactly pi*36*6 mm3.
    catalogue["primitives"]["import"] = {
        "description": "A STEP body or mesh (STL, OBJ, 3MF, GLB); meshes are repaired and sewn to a solid before booleans.",
        "params": [
            {"name": "source", "type": "string", "units": "", "default": None,
             "description": "STEP or mesh path relative to DATA_ROOT, under projects/ (e.g. projects/p/imports/part.stl)"},
            {"name": "remesh_tris", "type": "integer", "units": "", "default": 6000,
             "description": "Triangle budget for the remesh"},
        ],
    }
    for cap in capabilities._derive_modifier_capabilities():
        kind = cap.name.split("_", 1)[1] if "_" in cap.name else cap.name
        catalogue["modifiers"][kind] = {
            "description": cap.description,
            "params": [
                {"name": p.name, "type": p.type, "units": p.units, "default": p.default,
                 "description": p.description, "required": p.required, "minimum": p.minimum, "maximum": p.maximum}
                for p in cap.params if p.name not in ("project", "op")
            ],
        }
    from forma_cad.joints import default_params, JOINT_TYPES
    joint_params = [{"name": key, "default": value,
                     "units": "" if key in ("type", "count") else "mm"}
                    for key, value in default_params().items()]
    joint_params.extend([{"name": "axis", "default": None, "units": "", "options": ["x", "y", "z"]},
                         {"name": "seam", "default": None, "units": "mm", "description": "[x,y,z]; default is midpoint between pieces"}])
    catalogue["operations"] = {
        "group": {"route": "/forma/scene/group", "params": [{"name": "ids", "type": "array", "required": True}],
                  "description": "Group existing feature ids; use the dedicated service route, not scene_add."},
        "joint": {"route": "/forma/scene/joint", "params": [{"name": "a", "type": "string", "required": True},
                    {"name": "b", "type": "string", "required": True}, {"name": "params", "type": "object"}],
                  "description": "Join two existing features with parameters in mm; use the dedicated service route.",
                  "joint_types": list(JOINT_TYPES), "joint_params": joint_params},
    }
    catalogue["modes"] = ["add", "cut", "intersect"]
    catalogue["transform"] = {
        "pos": "[x, y, z] mm translation",
        "rot": {"axis": "[x, y, z]", "angle_deg": "degrees",
                "origin": "[x,y,z] mm, default [0,0,0]",
                "euler_alternative": "{x,y,z} degrees, applied X then Y then Z"},
        "scale": "uniform factor",
        "mirror": "[sx, sy, sz] each 1 or -1",
    }
    catalogue["units"] = "millimetres everywhere; angles in degrees"
    catalogue["how_to_build"] = (
        "1. gary_scene_add the biggest solid first. 2. Add each hole as a cylinder with mode "
        "'cut' positioned by center or transform.pos. 3. Read faces / bbox / measured.volume "
        "after every call and compare to your target. 4. gary_scene_undo when a step is "
        "wrong. 5. The STEP is at step_path when done."
    )
    return catalogue
