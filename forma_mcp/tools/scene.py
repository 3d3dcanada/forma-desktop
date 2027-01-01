"""GaryCAD MCP -- parametric scene tools: build a part by calling primitives with millimetres.

This is the lane for a model that cannot write build123d reliably. Instead of one shot of
Python that has to be right, the model calls `gary_scene_add` for a box, again for a
cylinder in `cut` mode, reads the faces / bounding box / volume that come back after every
call, and corrects as it goes. That incremental build-and-measure loop is what lifted a
fixed model from CAD score 0.360 to 0.457 and validity 88% to 100% on CADGenBench in June
2026 (pzfreo/build123d-mcp); GaryCAD already had the scene model underneath, it just had no
MCP surface.

The work is in `forma_mcp/scene_local.py`, on the project's document: the one the studio shows and
the eight core tools use.
"""

from __future__ import annotations

import json

from . import _names
from ._names import safe_project
from ..warm import WarmError, call


def _parse_json_arg(text: str, what: str) -> dict:
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"{what} is not valid JSON: {e}")
    if not isinstance(value, dict):
        raise ValueError(f"{what} must be a JSON object")
    return value


def register_scene_tools(server, forma_root):
    data_root = _names.data_root(forma_root)

    def _run(project: str, body: dict, operation: str) -> str:
        try:
            project = safe_project(data_root, project)
            reply = call("forma_mcp.scene_local:apply", project, operation, body)
        except (WarmError, ValueError) as e:
            reply = {"ok": False, "project": project, "error": str(e)}
        return json.dumps(reply)

    @server.tool()
    def gary_scene_types(type: str = "") -> str:
        """List every primitive and modifier the scene model can build, with parameter names and
        defaults; give a type for its descriptions, units and limits. Call this once before building. Primitives take `params`
        plus an optional `center` [x, y, z] mm and a `transform` {"pos": [x, y, z],
        "rot": {"axis": [0, 0, 1], "angle_deg": 45}, "scale": 1.0, "mirror": [1, 1, 1]}.
        `mode` is add | cut | intersect: a cylinder in `cut` mode is a hole. Modifiers that take
        a `target` want {"selector": "<face or edge id>"} from gary_scene_state's face_list.
        """
        whole = call("forma_mcp.scene_local:catalogue")
        if type:
            for group in ("primitives", "modifiers", "operations"):
                if type in whole[group]:
                    return json.dumps({"ok": True, "result": {"type": type, "kind": group, **whole[group][type]}})
            known = ", ".join([*whole["primitives"], *whole["modifiers"], *whole["operations"]])
            return json.dumps({"ok": False, "error": f"there is no type {type!r}; use one of {known}"})
        for group in ("primitives", "modifiers"):
            for entry in whole[group].values():
                entry.pop("description", None)
                entry["params"] = [{"name": p["name"], "default": p["default"]} for p in entry["params"]]
        return json.dumps({"ok": True, "result": whole})

    @server.tool()
    def gary_scene_add(
        project: str,
        type: str,
        params: str = "{}",
        mode: str = "add",
        transform: str = "{}",
        target: str = "",
    ) -> str:
        """Add one primitive or modifier to a project's parametric scene and return the
        measured result. A part is built as a sequence of these calls.

        Args:
            project: Project name under projects/ (created on first use)
            type: box | cylinder | sphere | cone | prism | tube | torus | wedge | pyramid |
                  half_sphere | rounded_box | slot | ... (see gary_scene_types) or a modifier
                  (pushpull | fillet | chamfer | shell | linear_pattern | circular_pattern | mirror | draft | reshape | without)
            params: JSON object of the type's parameters in mm, e.g. '{"size":[80,40,6]}' or
                    '{"radius":3.25,"height":10,"center":[25,20,3]}'
            mode: add | cut | intersect (a cylinder with mode "cut" is a hole)
            transform: JSON object, optional: '{"pos":[x,y,z],"rot":{"axis":[0,0,1],"angle_deg":45}}'
            target: JSON object for modifiers, optional: '{"selector":"o1.f3"}' (ids from gary_scene_state)
        Returns faces, edges, bbox, face_list, measured {size, volume}, features, step_path.
        """
        try:
            p = _parse_json_arg(params, "params")
            t = _parse_json_arg(transform, "transform")
            tg = _parse_json_arg(target, "target") if target else None
        except ValueError as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
        body = {"type": type, "params": p, "transform": t, "mode": mode}
        if tg:
            body["target"] = tg

        return _run(project, body, "add")

    @server.tool()
    def gary_scene_update(
        project: str,
        feature_id: str,
        params: str = "",
        transform: str = "",
        mode: str = "",
        name: str = "",
    ) -> str:
        """Change one existing feature's parameters, transform, combine mode or name. The
        whole part rebuilds from the feature list, so later features stay attached.

        Args:
            project: Project name
            feature_id: id from the features list returned by every scene tool
            params: JSON object of parameter changes (merged into the feature's params)
            transform: JSON object of transform changes (merged)
            mode: add | cut | intersect, or blank to keep
            name: label for the feature, or blank to keep
        """
        upd: dict = {"id": feature_id}
        try:
            if params:
                upd["params"] = _parse_json_arg(params, "params")
            if transform:
                upd["transform"] = _parse_json_arg(transform, "transform")
        except ValueError as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
        if mode:
            upd["mode"] = mode
        if name:
            upd["name"] = name
        return _run(project, {"updates": [upd]}, "update")

    @server.tool()
    def gary_scene_delete(project: str, feature_id: str) -> str:
        """Remove a feature and rebuild the part."""
        return _run(project, {"id": feature_id}, "delete")

    @server.tool()
    def gary_scene_undo(project: str) -> str:
        """Undo the last scene operation and return the rebuilt part's measurements."""
        return _run(project, {}, "undo")

    @server.tool()
    def gary_scene_redo(project: str) -> str:
        """Redo the last undone scene operation."""
        return _run(project, {}, "redo")

    @server.tool()
    def gary_scene_state(project: str) -> str:
        """Read a project's scene without changing it: features with ids, faces, edges, bbox,
        a face_list (id, surfaceType, area, center, normal) to pick modifier targets from,
        measured {size, volume}, and the STEP path."""
        return _run(project, {}, "state")
