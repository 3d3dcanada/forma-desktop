"""Unified capability contract — single source of truth for every GaryCAD verb.

Primitive and modifier lists come from catalogue.py, which needs no CAD kernel, so they can never drift.
The contract is emitted as JSON for docs/reference/garycad-capabilities.json and as
OpenAI/JSON-Schema tool definitions for docs/reference/garycad-tools.json.

Usage:
    from forma_cad.capabilities import CAPABILITIES
    print(CAPABILITIES.to_json())
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field

from forma_cad.catalogue import MODIFIER_PARAMS, MODIFIERS, PRIMITIVE_PARAMS, PRIMITIVES, ParamSchema

CONTRACT_VERSION = "1.0.0"


@dataclass
class Capability:
    name: str
    description: str
    surface: str  # "http" | "mcp" | "chat" | "ui"
    http_route: str | None = None
    http_method: str | None = None
    mcp_tool: str | None = None
    params: list[ParamSchema] = field(default_factory=list)
    example_call: dict | str | None = None


# A shape with no default outline needs one in its example, or the example would not build.
_EXAMPLE = {"sketch": {"profile": [[0, 0], [30, 0], [30, 20], [0, 20]]}, "text": {"text": "GaryCAD"}}


def _derive_primitive_capabilities():
    caps = []
    for kind in sorted(PRIMITIVES):
        if kind in ("group", "import", "script"):
            continue  # group and script have no verb of their own; import has its own dedicated capability below
        name = f"add_{kind}"
        caps.append(Capability(
            name=name,
            description=f"Add a {kind} primitive to the scene.",
            surface="http",
            http_route="/forma/document/op",
            http_method="POST",
            params=[
                ParamSchema("project", "string", "Project name", "", "", required=True),
                *PRIMITIVE_PARAMS[kind],
                ParamSchema("mode", "string", "Combine mode (add|cut|intersect)", "", "cut" if kind == "hole" else "add"),
            ],
            example_call={"project": "demo", "op": "body.add", "args": {"feature": {
                "type": kind, "params": {**_EXAMPLE.get(kind, {}),
                                         **{p.name: p.default for p in PRIMITIVE_PARAMS[kind]
                                            if p.default is not None and p.name not in ("center", "style")}}}}},
        ))
    return caps


def _derive_modifier_capabilities():
    caps = []
    for kind in sorted(MODIFIERS):
        caps.append(Capability(
            name=f"apply_{kind}",
            description=f"Add a {kind} to a body, as a step of its own.",
            surface="http",
            http_route="/forma/document/op",
            http_method="POST",
            params=[
                ParamSchema("project", "string", "Project name", "", "", required=True),
                *MODIFIER_PARAMS[kind],
            ],
            example_call={"project": "demo", "op": "feature.add", "body": "b1", "args": {
                "type": kind, "params": {p.name: p.default for p in MODIFIER_PARAMS[kind] if p.name != "target"}}},
        ))
    return caps


def _scene_tool_capabilities():
    """The scene model over MCP (2026-09-04): a model builds a part by calling primitives with
    millimetres and reads faces / bbox / volume after every call, instead of writing build123d
    in one shot. Same operations the studio drives over HTTP; the tools go through the running
    service when it is up so the viewport shows the build, else in-process."""
    project = ParamSchema("project", "string", "Project name under projects/", "", required=True)
    return [
        Capability(
            name="scene_types",
            description="Catalogue of every primitive and modifier the scene model builds, with exact parameter names, units and defaults.",
            surface="mcp", mcp_tool="gary_scene_types", params=[],
        ),
        Capability(
            name="scene_add",
            description="Add one primitive (box, cylinder, ...) or modifier to a project's parametric scene and return the measured result.",
            surface="mcp", mcp_tool="gary_scene_add",
            params=[
                project,
                ParamSchema("type", "string", "Primitive or modifier type (see scene_types)", "", required=True),
                ParamSchema("params", "string", "JSON object of parameters in mm", "", "{}"),
                ParamSchema("mode", "string", "add | cut | intersect", "", "add"),
                ParamSchema("transform", "string", "JSON object: pos / rot / scale / mirror", "", "{}"),
                ParamSchema("target", "string", "JSON object: modifier target selector", "", ""),
            ],
            example_call={"project": "bracket", "type": "cylinder", "params": '{"radius":3.25,"height":10,"center":[25,20,3]}', "mode": "cut"},
        ),
        Capability(
            name="scene_update",
            description="Change one feature's params, transform, mode or name; the part rebuilds with later features attached.",
            surface="mcp", mcp_tool="gary_scene_update",
            params=[
                project,
                ParamSchema("feature_id", "string", "Feature id", "", required=True),
                ParamSchema("params", "string", "JSON object of parameter changes", "", ""),
                ParamSchema("transform", "string", "JSON object of transform changes", "", ""),
                ParamSchema("mode", "string", "add | cut | intersect", "", ""),
                ParamSchema("name", "string", "Feature label", "", ""),
            ],
        ),
        Capability(
            name="scene_delete",
            description="Remove a feature and rebuild.",
            surface="mcp", mcp_tool="gary_scene_delete",
            params=[project, ParamSchema("feature_id", "string", "Feature id", "", required=True)],
        ),
        Capability(
            name="scene_undo", description="Undo the last scene operation.",
            surface="mcp", mcp_tool="gary_scene_undo", params=[project],
        ),
        Capability(
            name="scene_redo", description="Redo the last undone scene operation.",
            surface="mcp", mcp_tool="gary_scene_redo", params=[project],
        ),
        Capability(
            name="scene_state",
            description="Read a project's scene: features, faces, edges, bbox, a face list for targets, measured size and volume, STEP path.",
            surface="mcp", mcp_tool="gary_scene_state", params=[project],
        ),
    ]


def _build_capabilities():
    caps = []

    caps.extend(_derive_primitive_capabilities())
    caps.extend(_derive_modifier_capabilities())
    caps.extend(_scene_tool_capabilities())

    caps.append(Capability(
        name="generate",
        description="Generate a STEP file from build123d Python code or a natural language description.",
        surface="mcp",
        mcp_tool="gary_generate",
        params=[
            ParamSchema("project", "string", "Project name", "", required=True),
            ParamSchema("filename", "string", "Python source filename (e.g. box.py)", ""),
            ParamSchema("code", "string", "build123d Python defining gen_step(), or a mesh source defining gen_mesh()", ""),
            ParamSchema("description", "string", "Natural language part description", ""),
            ParamSchema("output", "string", "Custom STEP output path", ""),
            ParamSchema("provider", "string", "Codegen provider override", ""),
            ParamSchema("model", "string", "Model override", ""),
            ParamSchema("expected", "string", 'Target from the spec as JSON: {"bbox":[x,y,z],"volume":mm3,"relief":{...},"min_wall":{...}}; the part is measured against it', ""),
            ParamSchema("timeout_s", "integer", "Seconds the build may take", "s", 120, minimum=10, maximum=3600),
        ],
        example_call={"project": "demo", "filename": "box.py", "description": "50mm cube with 5mm holes",
                      "expected": '{"bbox":[50,50,50],"volume":124018}'},
    ))

    caps.append(Capability(
        name="inspect",
        description="Run geometric inspection on a STEP file: bounding box, volume, area, face/edge counts, reference planes.",
        surface="mcp",
        mcp_tool="gary_inspect",
        params=[
            ParamSchema("step_path", "string", "Absolute path to STEP file", "", required=True),
        ],
        example_call={"step_path": "/home/user/projects/demo/STEP/demo.step"},
    ))

    caps.append(Capability(
        name="inspect_diff",
        description="Compare two STEP files and report geometric differences.",
        surface="mcp",
        mcp_tool="gary_inspect_diff",
        params=[
            ParamSchema("left_step", "string", "Absolute path to before STEP", "", required=True),
            ParamSchema("right_step", "string", "Absolute path to after STEP", "", required=True),
        ],
        example_call={"left_step": "/tmp/a.step", "right_step": "/tmp/b.step"},
    ))

    caps.append(Capability(
        name="blueprint",
        description="Generate an ASME engineering drawing (DXF + PDF) from a STEP file.",
        surface="mcp",
        http_route="/forma/blueprint",
        http_method="GET",
        mcp_tool="gary_blueprint",
        params=[
            ParamSchema("step_path", "string", "Path to STEP file", "", required=True),
            ParamSchema("output_dxf", "string", "Output DXF path", ""),
            ParamSchema("views", "string", "Comma-separated views", "", "front,top,right,iso"),
            ParamSchema("sheet", "string", "Sheet size", "", "A3"),
            ParamSchema("material", "string", "Material for title block", "", "ASA"),
            ParamSchema("title", "string", "Drawing title", ""),
            ParamSchema("section", "string", "Section plane spec (e.g. z=10)", ""),
            ParamSchema("pdf", "boolean", "Export PDF", "", True),
        ],
        example_call={"step_path": "/tmp/demo.step", "views": "front,top,right,iso", "sheet": "A3"},
    ))

    caps.append(Capability(
        name="render",
        description="Render a PNG snapshot of a STEP file.",
        surface="mcp",
        mcp_tool="gary_render",
        params=[
            ParamSchema("step_path", "string", "Path to STEP file", "", required=True),
            ParamSchema("camera", "string", "Camera preset (iso, front, top, right, ...)", "", "iso"),
            ParamSchema("preset", "string", "Render style (solid, technical, clay, ...)", "", "solid"),
            ParamSchema("views", "string", 'One image ("iso") or a four-view sheet ("sheet")', "", "iso"),
        ],
        example_call={"step_path": "/tmp/demo.step", "camera": "iso", "preset": "solid"},
    ))

    caps.append(Capability(
        name="lint",
        description="Check a STEP or mesh for coincident faces, bodies below the floor, and walls under the nozzle limit.",
        surface="mcp",
        mcp_tool="gary_lint",
        params=[
            ParamSchema("path", "string", "Path to a STEP or mesh file", "", required=True),
            ParamSchema("eps", "number", "Coincidence tolerance", "mm", 0.05, minimum=0.0),
            ParamSchema("min_wall_mm", "number", "Wall limit; 0 skips the check", "mm", 0.8, minimum=0.0),
            ParamSchema("floor", "number", "Deck plane; a body below it is a finding", "mm", 0.0),
            ParamSchema("samples", "integer", "Ray samples for the wall check", "", 2000, minimum=1),
        ],
        example_call={"path": "/tmp/mountain.stl", "min_wall_mm": 1.6},
    ))

    caps.append(Capability(
        name="min_wall",
        description="Measure wall thickness around a point by ray cast: min, p05, median, and where the thinnest readings are.",
        surface="mcp",
        mcp_tool="gary_min_wall",
        params=[
            ParamSchema("path", "string", "Path to a STEP or mesh file", "", required=True),
            ParamSchema("around", "string", '"x,y,z" in mm; blank measures the whole part', "", ""),
            ParamSchema("dia", "number", "Diameter of the sampled sphere", "mm", 20.0, minimum=0.1),
            ParamSchema("samples", "integer", "Ray samples", "", 2000, minimum=1),
        ],
        example_call={"path": "/tmp/mountain.stl", "around": "133.5,-125,60", "dia": 24},
    ))

    caps.append(Capability(
        name="dfm",
        description="Check manufacturability in mm/mm3 for FDM, sheet metal, CNC or injection molding; report automated and manual coverage.",
        surface="mcp", mcp_tool="gary_dfm", http_route="/forma/dfm", http_method="POST",
        params=[ParamSchema("path", "string", "Path to STEP or mesh", "", required=True),
                ParamSchema("process", "string", "fdm|sheet_metal|cnc|injection_molding", "", "fdm")],
        example_call={"path": "projects/demo/STEP/demo.step", "process": "fdm"},
    ))

    caps.append(Capability(
        name="lookup",
        description="Query GaryCAD's marine engineering reference databases (materials, fasteners, gaskets, etc.).",
        surface="mcp",
        mcp_tool="gary_lookup",
        params=[
            ParamSchema("category", "string", "Database category", "", required=True),
            ParamSchema("query", "string", "Search term", ""),
            ParamSchema("fastener_type", "string", "Filter for fastener category (hex, countersunk, pan, nut, washer, nyloc)", ""),
            ParamSchema("variant", "string", "Filter for insert variant (short, standard, long)", ""),
        ],
        example_call={"category": "material", "query": "ASA"},
    ))

    caps.append(Capability(
        name="parts_search",
        description="Search the step.parts catalog for standard CAD parts (screws, nuts, bearings, etc.).",
        surface="mcp",
        mcp_tool="gary_parts_search",
        params=[
            ParamSchema("query", "string", "Search terms", "", required=True),
            ParamSchema("category", "string", "Filter by category", ""),
            ParamSchema("family", "string", "Filter by family (e.g. socket-head-cap-screw)", ""),
            ParamSchema("standard", "string", "Filter by standard (e.g. ISO 4762)", ""),
            ParamSchema("limit", "integer", "Max results", "", 10, minimum=1, maximum=50),
        ],
        example_call={"query": "M3 socket head", "category": "fastener", "limit": 5},
    ))

    caps.append(Capability(
        name="parts_download",
        description="Download a STEP file from the step.parts catalog.",
        surface="mcp",
        mcp_tool="gary_parts_download",
        params=[
            ParamSchema("query", "string", "Search query to find and download", ""),
            ParamSchema("part_id", "string", "Specific part ID from search results", ""),
            ParamSchema("out_dir", "string", "Download directory", "", ""),
        ],
        example_call={"query": "M5 hex nut"},
    ))

    caps.append(Capability(
        name="pipeline",
        description="Run the full GaryCAD pipeline: generate STEP -> inspect -> blueprint -> optional slice.",
        surface="mcp",
        mcp_tool="gary_pipeline",
        params=[
            ParamSchema("project", "string", "Project name", "", required=True),
            ParamSchema("filename", "string", "Source filename", ""),
            ParamSchema("code", "string", "build123d Python source", ""),
            ParamSchema("description", "string", "Natural language description for NIM codegen", ""),
            ParamSchema("material", "string", "Material", "", "ASA"),
        ],
        example_call={"project": "demo", "filename": "bracket.py", "description": "a mounting bracket"},
    ))

    caps.append(Capability(
        name="project_list",
        description="List all GaryCAD projects and their contents.",
        surface="mcp",
        mcp_tool="gary_project_list",
        params=[],
        example_call={},
    ))

    caps.append(Capability(
        name="project_create",
        description="Create a new GaryCAD project with directory structure and SPEC.md template.",
        surface="mcp",
        mcp_tool="gary_project_create",
        params=[
            ParamSchema("name", "string", "Project name (kebab-case)", "", required=True),
            ParamSchema("description", "string", "Short description", ""),
            ParamSchema("material", "string", "Default material", "", "ASA"),
        ],
        example_call={"name": "cable-junction", "description": "A waterproof cable junction box"},
))

    caps.append(Capability(
        name="printer_status",
        description="Get Prusa Core ONE L printer status (state, temperatures, current job).",
        surface="mcp",
        mcp_tool="gary_printer_status",
        params=[],
        example_call={},
    ))

    caps.append(Capability(
        name="printer_slice",
        description="Slice an STL/3MF file to gcode with material-matched print profile.",
        surface="mcp",
        mcp_tool="gary_printer_slice",
        params=[
            ParamSchema("input_path", "string", "Path to STL or 3MF", "", required=True),
            ParamSchema("material", "string", "Material profile", "", "ASA"),
            ParamSchema("output_path", "string", "Output gcode path", ""),
        ],
        example_call={"input_path": "/tmp/part.stl", "material": "ASA"},
    ))

    caps.append(Capability(
        name="printer_upload",
        description="Upload a gcode file to the Prusa Core ONE L printer.",
        surface="mcp",
        mcp_tool="gary_printer_upload",
        params=[
            ParamSchema("filepath", "string", "Path to gcode file", "", required=True),
        ],
        example_call={"filepath": "/tmp/part.gcode"},
    ))

    caps.append(Capability(
        name="printer_print",
        description="Start printing a gcode file already on the printer.",
        surface="mcp",
        mcp_tool="gary_printer_print",
        params=[
            ParamSchema("filename", "string", "Gcode filename on printer", "", required=True),
        ],
        example_call={"filename": "bracket.gcode"},
    ))

    caps.append(Capability(
        name="provider_status",
        description="Show code-generation provider status (NVIDIA NIM / Ollama / OpenAI-compatible).",
        surface="mcp",
        mcp_tool="gary_provider_status",
        params=[],
        example_call={},
    ))

    caps.append(Capability(
        name="set_key",
        description="Persist a codegen config value (API key, provider, model) to ~/.config/3d3d/forma.env.",
        surface="mcp",
        mcp_tool="gary_set_key",
        params=[
            ParamSchema("name", "string", "Config key name (e.g. NVIDIA_API_KEY)", "", required=True),
            ParamSchema("value", "string", "Value to store", "", required=True),
        ],
        example_call={"name": "NVIDIA_API_KEY", "value": "nvapi-..."},
    ))

    caps.append(Capability(
        name="import_file",
        description="Bring a STEP, BREP, STL, 3MF, OBJ, GLB or glTF file into a project, one body for each solid in it.",
        surface="http",
        http_route="/forma/document/import",
        http_method="POST",
        params=[
            ParamSchema("project", "string", "Project name", "", required=True),
            ParamSchema("filename", "string", "Its name, with the ending", "", required=True),
            ParamSchema("data_b64", "string", "The file in base64", "", required=True),
        ],
        example_call={"project": "demo", "filename": "part.stl", "data_b64": "..."},
    ))

    caps.append(Capability(
        name="check",
        description="Is the part right to print, and do the bodies fit each other? Every kind but slice answers at once.",
        surface="http",
        http_route="/forma/check",
        http_method="POST",
        params=[
            ParamSchema("project", "string", "Project name", "", required=True),
            ParamSchema("kinds", "list", "Any of walls, overhang, room, fit, interference, slice", "", required=True),
            ParamSchema("bodies", "list", "Body ids (left out: every body that is shown)", ""),
            ParamSchema("clearance", "number", "For fit: the least gap on each side, mm", "mm", 0.2),
            ParamSchema("printer", "dict", "{id} from the printers of /forma/config, or {size:[x,y,z]}", ""),
        ],
        example_call={"project": "demo", "kinds": ["walls", "overhang"]},
    ))

    return caps


class CapabilityContract:
    def __init__(self):
        self.version = CONTRACT_VERSION
        self.capabilities = _build_capabilities()
        self.primitive_set = None
        self.modifier_set = None
        self._dict_cache: dict | None = None
        self._tools_cache: list[dict] | None = None

    def _load_sets(self):
        if self.primitive_set is None:
            self.primitive_set = PRIMITIVES
            self.modifier_set = MODIFIERS

    def to_dict(self) -> dict:
        self._load_sets()
        if self._dict_cache is not None:
            return self._dict_cache
        result = {
            "contractVersion": self.version,
            "primitives": sorted(self.primitive_set),
            "modifiers": sorted(self.modifier_set),
            "capabilities": [asdict(c) for c in self.capabilities],
        }
        self._dict_cache = result
        return result

    def to_json(self, indent=2) -> str:
        return json.dumps(self.to_dict(), indent=indent, default=str)

    def to_tool_definitions(self) -> list[dict]:
        if self._tools_cache is not None:
            return self._tools_cache
        tools = []
        for cap in self.capabilities:
            if not cap.mcp_tool:
                continue
            props = {}
            required = []
            for p in cap.params:
                param_type = {"string": "string", "number": "number", "integer": "integer", "boolean": "boolean", "array": "array", "dict": "object"}.get(p.type, "string")
                schema = {"type": param_type, "description": p.description}
                if p.default is not None:
                    schema["default"] = p.default
                if p.minimum is not None:
                    schema["minimum"] = p.minimum
                if p.maximum is not None:
                    schema["maximum"] = p.maximum
                props[p.name] = schema
                if p.required:
                    required.append(p.name)
            tools.append({
                "type": "function",
                "function": {
                    "name": cap.mcp_tool,
                    "description": cap.description,
                    "parameters": {
                        "type": "object",
                        "properties": props,
                        "required": required,
                    },
                },
            })
        self._tools_cache = tools
        return tools

    def to_tools_json(self, indent=2) -> str:
        return json.dumps(self.to_tool_definitions(), indent=indent)

    def check_mcp_parity(self, mcp_tool_names: set[str]) -> list[str]:
        errors = []
        contract_tools = {c.mcp_tool for c in self.capabilities if c.mcp_tool}
        for tool in contract_tools:
            if tool not in mcp_tool_names:
                errors.append(f"Contract has tool '{tool}' but no MCP tool registered")
        for tool in mcp_tool_names:
            if tool not in contract_tools:
                errors.append(f"MCP has tool '{tool}' but not in contract (add or mark UI-only)")
        return errors


CAPABILITIES = CapabilityContract()


def emit_json_docs(forma_root: str | None = None):
    if forma_root is None:
        forma_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ref_dir = os.path.join(forma_root, "docs", "reference")
    os.makedirs(ref_dir, exist_ok=True)

    cap_path = os.path.join(ref_dir, "garycad-capabilities.json")
    with open(cap_path, "w") as f:
        f.write(CAPABILITIES.to_json())

    tools_path = os.path.join(ref_dir, "garycad-tools.json")
    with open(tools_path, "w") as f:
        f.write(CAPABILITIES.to_tools_json())

    return cap_path, tools_path


def check_mcp_parity(forma_root: str | None = None) -> list[str]:
    if forma_root is None:
        forma_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if forma_root not in sys.path:
        sys.path.insert(0, forma_root)

    from forma_mcp.server import server
    tools = server._tool_manager.list_tools()
    mcp_names = {t.name for t in tools}
    return CAPABILITIES.check_mcp_parity(mcp_names)


if __name__ == "__main__":
    import sys
    if "--check-mcp" in sys.argv:
        errors = check_mcp_parity()
        if errors:
            for e in errors:
                print(f"MCP PARITY ERROR: {e}")
            sys.exit(1)
        else:
            print("MCP parity check passed")
    else:
        paths = emit_json_docs()
        print(f"Wrote {paths[0]}")
        print(f"Wrote {paths[1]}")
        print("Capabilities contract OK")