"""Normalize every published MCP tool while preserving its call signature."""
from __future__ import annotations

from functools import partial, wraps
import inspect
import json
import os

from forma_cad.contract import error_reason, result_payload

# The published descriptions stay short; parameter names/types remain in the tool schema.
DESCRIPTIONS = {
    "gary_generate": "Generate and measure CAD in mm/mm3 from Python or a description; timeout_s 10..3600. Refuses escaping project paths and failed dimensional assertions.",
    "gary_inspect": "Inspect a STEP or mesh in mm/mm3 with exact STEP bounds and volume. Refuses missing or unreadable geometry; mesh volume requires a closed mesh.",
    "gary_inspect_diff": "Compare two STEP files with before/after measurements in mm/mm3. Refuses missing or unreadable inputs; inspection timeout is 60 seconds.",
    "gary_blueprint": "Draw a STEP as DXF/PDF, dimensions in mm; sheets A4..A0 and optional section z=mm. Refuses missing geometry or drafting failure; default timeout 120 seconds.",
    "gary_lint": "Check STEP/mesh coincidence, floor and wall thickness in mm; defaults eps=.05, wall=.8, samples=2000. Reports findings and refuses unreadable geometry.",
    "gary_min_wall": "Measure wall thickness in mm around x,y,z (blank means whole part), dia=20 mm and samples=2000. Refuses unreadable geometry or malformed coordinates.",
    "gary_lookup": "Look up marine material/fastener/fit references; dimensions are mm unless a field names another unit. Refuses unknown categories; use fastener-model for modelled hardware.",
    "gary_printer_status": "Read the status of the printer that is set up (any with PrusaLink); temperatures are Celsius, geometry units are mm. Returns an error when the printer or credentials are unavailable.",
    "gary_printer_slice": "Slice STL/3MF geometry in mm with the selected material profile. Refuses missing files, unavailable slicer or unknown profiles; does not start a print.",
    "gary_printer_upload": "Upload an existing gcode file to the configured printer; geometry units are mm. Refuses unreadable files or printer errors; requires explicit hardware authorization.",
    "gary_printer_print": "Start an existing printer gcode file; geometry units are mm. Refuses printer errors; requires explicit authorization to start real hardware.",
    "gary_project_list": "List project files without measuring geometry (CAD units are mm). Reports filesystem failures; no provider or printer action.",
    "gary_project_create": "Create a project and specification for CAD in mm. Names allow letters/digits/_/-, at most 64 characters; refuses existing projects and escaping paths.",
    "gary_pipeline": "Generate, inspect, blueprint and optionally slice geometry in mm/mm3; timeout_s 10..3600. Refuses escaping paths and failed measurements; slice defaults false.",
    "gary_render": "Render STEP/mesh geometry in mm as a PNG or four-view sheet. Refuses missing/unreadable inputs or snapshot failure; default snapshot timeout 120 seconds.",
    "gary_parts_search": "Search step.parts for catalogue metadata; dimensions are mm unless labelled otherwise. Limit is 1..50; refuses unavailable catalogue and invalid limits.",
    "gary_parts_download": "Download and measure a catalogue STEP in mm/mm3 by query or part_id. Refuses an empty query/id or download failure; timeout 60 seconds.",
    "gary_provider_status": "Read provider readiness and masked key status; no geometry (CAD uses mm). Inference is not run; missing credentials or endpoints are reported per provider.",
    "gary_set_key": "Store a provider setting locally with mode 600; no geometry (CAD uses mm). Refuses invalid setting names and reports write failures; secret values are masked.",
    "gary_scene_types": "List all scene types with parameters and defaults in mm/degrees; give a type for its units and limits. Refuses unknown types; no geometry is created.",
    "gary_scene_add": "Add a primitive or modifier using mm/degrees, then return exact measurements. Refuses invalid parameters, project names and cut/intersect without a starting solid.",
    "gary_scene_update": "Update one feature using mm/degrees and rebuild the measured scene. Refuses unknown ids/parameters, malformed JSON and modes outside add/cut/intersect.",
    "gary_scene_delete": "Delete a feature and its dependents, then measure the rebuilt scene in mm/mm3. Refuses invalid project names or missing feature ids.",
    "gary_scene_undo": "Undo one scene operation and measure the rebuilt scene in mm/mm3. Refuses invalid project names; an empty history keeps the current scene.",
    "gary_scene_redo": "Redo one scene operation and measure the rebuilt scene in mm/mm3. Refuses invalid project names; an empty redo history keeps the current scene.",
    "gary_scene_state": "Read features and at most 64 face descriptors with bbox/volume in mm/mm3. Refuses invalid project names or unavailable geometry measurements.",
    "gary_dfm": "Check STEP/mesh manufacturability in mm/mm3; default process fdm, also sheet_metal, cnc and injection_molding. Refuses unsupported processes or unreadable geometry; coverage states manual checks.",
}

_GEOMETRY_TOOLS = {"gary_generate", "gary_inspect", "gary_inspect_diff", "gary_blueprint", "gary_lint", "gary_min_wall", "gary_pipeline", "gary_render", "gary_parts_download", "gary_printer_slice", "gary_dfm"}


_READS = {"gary_inspect", "gary_inspect_diff", "gary_lint", "gary_min_wall", "gary_lookup", "gary_printer_status",
          "gary_project_list", "gary_parts_search", "gary_provider_status", "gary_scene_types", "gary_scene_state", "gary_dfm"}
# Replaces or removes something, or starts a real machine.
_DESTROYS = {"gary_generate", "gary_pipeline", "gary_scene_delete", "gary_scene_update", "gary_set_key", "gary_printer_print"}
_OUTSIDE = {"gary_parts_search", "gary_parts_download", "gary_printer_status", "gary_printer_upload", "gary_printer_print",
            "gary_provider_status", "gary_generate", "gary_pipeline"}


def annotations_for(name: str):
    from mcp.types import ToolAnnotations
    reads = name in _READS
    return ToolAnnotations(readOnlyHint=reads, destructiveHint=False if reads else name in _DESTROYS,
                           idempotentHint=reads, openWorldHint=name in _OUTSIDE)


def _measure_file(path):
    if not isinstance(path, str) or not os.path.isfile(path):
        return None
    if not path.lower().endswith((".step", ".stp", ".stl", ".obj", ".3mf", ".ply", ".glb")):
        return None
    from .tools.cad import measure_file
    return measure_file(path)


def _tool_measurement(name, payload, arguments):
    if payload.get("measured") is not None or not payload.get("ok"):
        return
    if name not in _GEOMETRY_TOOLS:
        return
    if name == "gary_inspect_diff":
        pair = {side: _measure_file(arguments.get(f"{side}_step")) for side in ("left", "right")}
        if all(pair.values()):
            payload["measured"] = pair
            return
    nested = payload.get("result") if isinstance(payload.get("result"), dict) else {}
    paths = payload.get("paths") or {}
    downloads = nested.get("downloads")
    if isinstance(downloads, list) and downloads:
        measurements = [_measure_file(item.get("path")) for item in downloads if isinstance(item, dict)]
        if len(measurements) == len(downloads) and all(value is not None for value in measurements):
            payload["measured"] = measurements[0] if len(measurements) == 1 else {"parts": measurements}
            return
    candidates = [payload.get("step_path"), nested.get("step_path"), nested.get("path")]
    candidates += [paths.get(key) for key in ("step", "mesh", "model", "input")]
    candidates += [arguments.get(key) for key in ("step_path", "path", "input_path")]
    for path in candidates:
        measured = _measure_file(path)
        if measured is not None:
            payload["measured"] = measured
            return
    payload.update(ok=False, error="operation finished, but its geometry could not be measured", measured=None,
                   measurement_reason="geometry measurement unavailable")


def off_the_loop(fn):
    """A tool as the live server runs it: in a thread, so pings, cancellation and the end of
    the session are heard while a part builds. A cancelled call stops the work too."""
    import anyio
    from .warm import warm

    @wraps(fn)
    async def call(*args, **kwargs):
        try:
            return await anyio.to_thread.run_sync(partial(fn, *args, **kwargs), abandon_on_cancel=True)
        except anyio.get_cancelled_exc_class():
            warm.cancel()
            raise
    return call


def _missing_extra(tool: str, payload: dict) -> None:
    """A tool whose packages are not installed says how to install them."""
    said = " ".join(str(e) for e in payload.get("errors") or [payload.get("error") or ""])
    if not payload.get("ok") and "No module named 'httpx'" in said:
        from .place import install_line
        extra = "printer" if "printer" in tool else "gen"
        payload["errors"] = [f"{tool} needs the {extra} extra. Install it with: {install_line(extra)}"]
        payload["error"] = payload["errors"][0]


class ContractServer:
    """Registration adapter; FastMCP still owns schemas, validation and transport."""
    def __init__(self, server):
        self.server = server

    def tool(self, *args, **kwargs):
        def register(fn):
            signature = inspect.signature(fn)

            @wraps(fn)
            def call(*call_args, **call_kwargs):
                try:
                    raw = fn(*call_args, **call_kwargs)
                    payload = result_payload(json.loads(raw) if isinstance(raw, str) else raw)
                    bound = signature.bind(*call_args, **call_kwargs)
                    bound.apply_defaults()
                    _tool_measurement(fn.__name__, payload, bound.arguments)
                    _missing_extra(fn.__name__, payload)
                    return json.dumps(result_payload(payload), allow_nan=False, separators=(",", ":"))
                except Exception as exc:
                    return json.dumps(result_payload({"ok": False, "error": f"{type(exc).__name__}: {error_reason(exc)}"}), allow_nan=False, separators=(",", ":"))

            description = DESCRIPTIONS.get(fn.__name__)
            if description:
                call.__doc__ = description
            kwargs.setdefault("annotations", annotations_for(fn.__name__))
            kwargs.setdefault("structured_output", False)       # the text is the whole answer; do not send it twice
            return self.server.tool(*args, **kwargs)(call)
        return register
