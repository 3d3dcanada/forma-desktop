"""What GaryCAD can build, described without the CAD kernel.

One table for every primitive and modifier: its parameters, their units, limits and the default
the kernel uses when a parameter is left out. The service's shape list, the MCP catalogue and the
input checks all read it, so what is advertised is what is accepted. Nothing here imports
build123d, so the list is ready the moment the service starts; `forma_cad/tests/test_catalogue.py` builds
every shape and fails when the kernel and this table disagree.

`feature_input()` is the one gate for a new or changed feature. It refuses what it does not know,
by name, and turns the words people use for sizes into the kernel's own parameters.
"""
from __future__ import annotations

import difflib
import math
from dataclasses import dataclass

from .errors import InputError

PRIMITIVES = {"box", "cylinder", "sphere", "cone", "grommet", "prism", "tube",
              "torus", "rounded_box", "slot", "wedge", "revolve", "sketch", "group",
              "pyramid", "half_sphere", "loft", "sweep",
              "import", "flap", "mounting_hole", "hole", "text", "connector",
              # WO-39 streamlined shapes + the bezel template (WO-41/43)
              "torpedo", "teardrop", "ogive", "airfoil", "light_bezel",
              "mesh",       # the triangles of a file, every one of them (net_steps.py)
              "script"}     # what a part's code makes (script_step.py); it comes in as a body, never as a step that somebody adds
# These work on a body of triangles only.
MESH_MODIFIERS = {"resize", "lighten", "mend", "fill", "hollow"}
MODIFIERS = {"pushpull", "fillet", "chamfer", "shell", "linear_pattern", "circular_pattern", "mirror", "draft", "trim", "reshape", "without", *MESH_MODIFIERS}
# How a piece combines with the body built so far. This is Tinkercad's whole model — a shape is
# either added, or it is a hole — with intersect as the third case the kernel gives us for free.
BOOL_MODE = {"add": "fuse", "cut": "cut", "intersect": "common"}
# A joint is not a solid and not a modifier of the running shape: it is a linked
# relationship between two pieces that evaluate() applies to BOTH of them (WO-25).
JOINTS = {"joint"}


@dataclass
class ParamSchema:
    name: str
    type: str
    description: str = ""
    units: str = ""
    default: object = None
    minimum: float | None = None
    maximum: float | None = None
    required: bool = False


# ---------------------------------------------------------------------------
# template-backed shapes: the schema the studio builds its number rows from
# ---------------------------------------------------------------------------
# parameter schema for the UI (label, key, default, step)
GROMMET_PARAMS = [
    {"key": "id",               "label": "Bore Ø (through-hole)",    "default": 23.0, "step": 0.5},
    {"key": "gd",               "label": "Neck Ø (panel hole)",      "default": 30.0, "step": 0.5},
    {"key": "od_inner",         "label": "Inner flange Ø",           "default": 35.0, "step": 0.5},
    {"key": "od",               "label": "Outer flange Ø (flat)",    "default": 38.0, "step": 0.5},
    {"key": "flange_thickness", "label": "Flange thickness",         "default": 3.0,  "step": 0.1},
    {"key": "gw",               "label": "Neck length (panel thick)", "default": 6.0, "step": 0.1},
    {"key": "rib_count",        "label": "Bore wall ribs",           "default": 0,    "step": 1},
    {"key": "rib_height",       "label": "Rib depth",                "default": 0.8,  "step": 0.1},
    {"key": "rib_width",        "label": "Rib width",                "default": 1.2,  "step": 0.1},
    {"key": "web_count",        "label": "Fingers (0=none, 3=⊛)",   "default": 3,    "step": 1},
    {"key": "web_width",        "label": "Finger width",             "default": 1.2,  "step": 0.1},
    {"key": "web_thickness",    "label": "Finger thickness",         "default": 1.0,  "step": 0.1},
    {"key": "cap_bottom",       "label": "Close outer end",          "default": 0,    "step": 1},
    {"key": "cap_top",          "label": "Close inner end",          "default": 0,    "step": 1},
    {"key": "cap_thickness",    "label": "End cap thickness",        "default": 1.5,  "step": 0.1},
]
# parameter schemas for the UI (key/label/default/step, options for enums)
TORPEDO_PARAMS = [
    {"key": "length",        "label": "Length",                 "default": 60.0, "step": 1.0, "min": 1.0},
    {"key": "max_diameter",  "label": "Max Ø",                  "default": 20.0, "step": 0.5, "min": 0.5},
    {"key": "nose_fraction", "label": "Nose fraction (0-0.5)",  "default": 0.3,  "step": 0.05, "min": 0.05, "max": 0.5},
    {"key": "tail_fraction", "label": "Tail fraction (0-0.5)",  "default": 0.3,  "step": 0.05, "min": 0.0,  "max": 0.5},
    {"key": "tail_diameter", "label": "Tail Ø (0 = point)",     "default": 0.0,  "step": 0.5, "min": 0.0},
]
TEARDROP_PARAMS = [
    {"key": "length",        "label": "Length",                 "default": 50.0, "step": 1.0, "min": 1.0},
    {"key": "max_diameter",  "label": "Max Ø",                  "default": 22.0, "step": 0.5, "min": 0.5},
    {"key": "nose_fraction", "label": "Nose fraction (0.1-0.6)", "default": 0.35, "step": 0.05, "min": 0.1, "max": 0.6},
]
OGIVE_PARAMS = [
    {"key": "length",        "label": "Length",                 "default": 40.0, "step": 1.0, "min": 1.0},
    {"key": "base_diameter", "label": "Base Ø",                 "default": 20.0, "step": 0.5, "min": 0.5},
]
AIRFOIL_PARAMS = [
    {"key": "chord",          "label": "Chord",                  "default": 60.0,  "step": 1.0, "min": 1.0},
    {"key": "span",           "label": "Span",                   "default": 100.0, "step": 1.0, "min": 1.0},
    {"key": "thickness_pct",  "label": "Thickness % (NACA xxTT)", "default": 12.0, "step": 1.0, "min": 1.0, "max": 40.0},
    {"key": "camber_pct",     "label": "Camber % (0 = symmetric)", "default": 0.0, "step": 0.5, "min": 0.0, "max": 9.0},
    {"key": "camber_pos_pct", "label": "Camber position %",      "default": 40.0,  "step": 5.0, "min": 10.0, "max": 90.0},
]
LIGHT_BEZEL_PARAMS = [
    {"key": "outer_base_d",   "label": "Outer Ø at rim",         "default": 84.0, "step": 0.5, "min": 10.0},
    {"key": "outer_top_d",    "label": "Outer Ø at top",         "default": 82.0, "step": 0.5, "min": 10.0},
    {"key": "height",         "label": "Height",                 "default": 12.0, "step": 0.5, "min": 3.0},
    {"key": "wall",           "label": "Wall thickness",         "default": 2.0,  "step": 0.1, "min": 0.5},
    {"key": "bore_d",         "label": "Bore Ø (opening)",       "default": 50.8, "step": 0.1, "min": 5.0},
    {"key": "bevel",          "label": "Top edge bevel",         "default": 1.5,  "step": 0.1, "min": 0.0},
    {"key": "nub_style",      "label": "Nub style",              "default": "cone", "options": ["cone", "oval", "tab"]},
    {"key": "nub_count",      "label": "Nub count",              "default": 3,    "step": 1,   "min": 0, "max": 12},
    {"key": "nub_d",          "label": "Nub size (top-to-bottom)", "default": 5.0, "step": 0.5, "min": 1.0},
    {"key": "nub_protrusion", "label": "Nub protrusion",         "default": 2.5,  "step": 0.1, "min": 0.2},
    {"key": "nub_len",        "label": "Nub length (oval/tab)",  "default": 6.0,  "step": 0.5, "min": 1.0},
    {"key": "nub_z",          "label": "Nub height from rim",    "default": 3.0,  "step": 0.5, "min": 0.0},
    {"key": "nub_start_deg",  "label": "First nub angle",        "default": 0.0,  "step": 5,   "min": 0.0, "max": 360.0},
]

# Schemas for the ops.make_primitive-backed engineering primitives (WO-20 fit
# tools + exact shapes SketchForge can only approximate as meshes). Param names
# mirror ops.make_primitive / capabilities.py exactly.
CONNECTOR_PARAMS = [
    {"key": "width",     "label": "Tenon width",                  "default": 10.0, "step": 0.5, "min": 0.5},
    {"key": "depth",     "label": "Tenon depth",                  "default": 8.0,  "step": 0.5, "min": 0.5},
    {"key": "height",    "label": "Height above seam",            "default": 8.0,  "step": 0.5, "min": 0.5},
    {"key": "clearance", "label": "Press-fit clearance (socket)", "default": 0.2,  "step": 0.05, "min": 0.0},
    {"key": "fillet_r",  "label": "Corner fillet",                "default": 1.5,  "step": 0.1, "min": 0.0},
    {"key": "socket",    "label": "Socket (1) / peg (0)",         "default": 0,    "step": 1,   "min": 0, "max": 1},
]
MOUNTING_HOLE_PARAMS = [
    {"key": "radius",    "label": "Hole radius",        "default": 2.2, "step": 0.1, "min": 0.1},
    {"key": "height",    "label": "Hole depth",         "default": 10.0, "step": 0.5, "min": 0.5},
    {"key": "clearance", "label": "Clearance",          "default": 0.2, "step": 0.05, "min": 0.0},
    {"key": "cb_radius", "label": "Counterbore radius", "default": 4.5, "step": 0.1, "min": 0.0},
    {"key": "cb_depth",  "label": "Counterbore depth",  "default": 0.0, "step": 0.5, "min": 0.0},
]
FLAP_PARAMS = [
    {"key": "length",    "label": "Length",         "default": 25.0, "step": 0.5, "min": 1.0},
    {"key": "width",     "label": "Width",          "default": 15.0, "step": 0.5, "min": 1.0},
    {"key": "height",    "label": "Thickness",      "default": 3.0,  "step": 0.5, "min": 0.5},
    {"key": "hole_d",    "label": "Hole Ø",         "default": 4.2,  "step": 0.1, "min": 0.0},
    {"key": "clearance", "label": "Hole clearance", "default": 0.2,  "step": 0.05, "min": 0.0},
    {"key": "fillet_r",  "label": "Corner fillet",  "default": 3.0,  "step": 0.5, "min": 0.0},
]
TUBE_PARAMS = [
    {"key": "outer_r", "label": "Outer radius", "default": 9.0, "step": 0.5, "min": 0.5},
    {"key": "inner_r", "label": "Inner radius", "default": 5.0, "step": 0.5, "min": 0.1},
    {"key": "height",  "label": "Height",       "default": 14.0, "step": 0.5, "min": 0.5},
]
TORUS_PARAMS = [
    {"key": "major_r", "label": "Ring radius",          "default": 10.0, "step": 0.5, "min": 0.5},
    {"key": "minor_r", "label": "Cross-section radius", "default": 3.0,  "step": 0.5, "min": 0.1},
]
PRISM_PARAMS = [
    {"key": "sides",  "label": "Sides",                "default": 6,    "step": 1,   "min": 3, "max": 128},
    {"key": "radius", "label": "Circumscribed radius", "default": 10.0, "step": 0.5, "min": 0.5},
    {"key": "height", "label": "Height",               "default": 12.0, "step": 0.5, "min": 0.5},
]
SLOT_PARAMS = [
    {"key": "length", "label": "Length", "default": 26.0, "step": 0.5, "min": 0.5},
    {"key": "width",  "label": "Width",  "default": 10.0, "step": 0.5, "min": 0.5},
    {"key": "height", "label": "Height", "default": 8.0,  "step": 0.5, "min": 0.5},
]

# The parametric catalog served to front ends (studio Shapes menu + library
# panel). Each entry: type (feature type in scene.PRIMITIVES), label, params
# schema. Ordered: marine parts, engineering fit tools (WO-20), engineered
# templates, streamlined shapes (WO-39), exact primitives.
PARAMETRIC_CATALOG = [
    {"type": "light_bezel",   "label": "Light bezel (ring)",          "params": LIGHT_BEZEL_PARAMS},
    {"type": "connector",     "label": "Connector (click tenon/socket)", "params": CONNECTOR_PARAMS},
    {"type": "mounting_hole", "label": "Mounting hole (counterbore)", "params": MOUNTING_HOLE_PARAMS},
    {"type": "flap",          "label": "Mounting tab / flap",         "params": FLAP_PARAMS},
    {"type": "grommet",       "label": "Grommet (cable plug)",        "params": GROMMET_PARAMS},
    {"type": "torpedo",       "label": "Torpedo / capsule",           "params": TORPEDO_PARAMS},
    {"type": "teardrop",      "label": "Teardrop",                    "params": TEARDROP_PARAMS},
    {"type": "ogive",         "label": "Ogive nose cone",             "params": OGIVE_PARAMS},
    {"type": "airfoil",       "label": "Airfoil wing (NACA 4-digit)", "params": AIRFOIL_PARAMS},
    {"type": "tube",          "label": "Tube (exact)",                "params": TUBE_PARAMS},
    {"type": "torus",         "label": "Torus (exact)",               "params": TORUS_PARAMS},
    {"type": "prism",         "label": "Prism (n-sided)",             "params": PRISM_PARAMS},
    {"type": "slot",          "label": "Slot",                        "params": SLOT_PARAMS},
]

# type -> schema, for dispatch (scene._make_primitive_shape).
PARAMETRIC_SCHEMAS = {entry["type"]: entry["params"] for entry in PARAMETRIC_CATALOG}


# ---------------------------------------------------------------------------
# every primitive, with the default the kernel uses when a parameter is left out
# ---------------------------------------------------------------------------
_CENTER = ParamSchema("center", "array", "Translation of the primitive", "mm", [0.0, 0.0, 0.0])

PRIMITIVE_PARAMS: dict[str, list[ParamSchema]] = {
    "box": [
        ParamSchema("size", "array", "Length, width, height (X, Y, Z). Or give length, width and height by name", "mm", [10, 10, 10], minimum=0.1),
        _CENTER,
    ],
    "cylinder": [
        ParamSchema("radius", "number", "Radius. Or give diameter", "mm", 5, minimum=0.1),
        ParamSchema("height", "number", "Height", "mm", 10, minimum=0.1),
        _CENTER,
    ],
    "sphere": [
        ParamSchema("radius", "number", "Radius", "mm", 5, minimum=0.1),
        _CENTER,
    ],
    "cone": [
        ParamSchema("radius1", "number", "Bottom radius", "mm", 5, minimum=0),
        ParamSchema("radius2", "number", "Top radius", "mm", 0, minimum=0),
        ParamSchema("height", "number", "Height", "mm", 10, minimum=0.1),
        _CENTER,
    ],
    "prism": [
        ParamSchema("sides", "integer", "Number of sides", "", 6, minimum=3, maximum=128),
        ParamSchema("radius", "number", "Circumscribed radius", "mm", 8, minimum=0.1),
        ParamSchema("height", "number", "Height", "mm", 10, minimum=0.1),
        _CENTER,
    ],
    "tube": [
        ParamSchema("outer_r", "number", "Outer radius", "mm", 8, minimum=0.1),
        ParamSchema("inner_r", "number", "Inner radius", "mm", 5, minimum=0.1),
        ParamSchema("height", "number", "Height", "mm", 10, minimum=0.1),
        _CENTER,
    ],
    "torus": [
        ParamSchema("major_r", "number", "Major radius (ring)", "mm", 10, minimum=0.1),
        ParamSchema("minor_r", "number", "Minor radius (cross-section)", "mm", 3, minimum=0.1),
        _CENTER,
    ],
    "rounded_box": [
        ParamSchema("size", "array", "Width, depth, height", "mm", [20, 20, 10], minimum=0.1),
        ParamSchema("radius", "number", "Corner radius", "mm", 3, minimum=0),
        _CENTER,
    ],
    "slot": [
        ParamSchema("length", "number", "Slot length", "mm", 24, minimum=0.1),
        ParamSchema("width", "number", "Slot width", "mm", 10, minimum=0.1),
        ParamSchema("height", "number", "Slot height", "mm", 8, minimum=0.1),
        _CENTER,
    ],
    "wedge": [
        ParamSchema("size", "array", "Width, depth, height", "mm", [20, 20, 12], minimum=0.1),
        _CENTER,
    ],
    "pyramid": [
        ParamSchema("size", "array", "Base X/Y and height", "mm", [20, 20, 20], minimum=0.1),
        ParamSchema("sides", "integer", "Base sides", "", 4, minimum=3, maximum=128),
        _CENTER,
    ],
    "half_sphere": [
        ParamSchema("radius", "number", "Upper hemisphere radius", "mm", 10, minimum=0.1),
        _CENTER,
    ],
    "flap": [
        ParamSchema("length", "number", "Flap length", "mm", 25, minimum=0.1),
        ParamSchema("width", "number", "Flap width", "mm", 15, minimum=0.1),
        ParamSchema("height", "number", "Flap thickness", "mm", 3, minimum=0.1),
        ParamSchema("hole_d", "number", "Mounting hole diameter", "mm", 4.2, minimum=0),
        ParamSchema("clearance", "number", "Hole clearance tolerance", "mm", 0.2, minimum=0),
        ParamSchema("fillet_r", "number", "Corner fillet radius, at most half the shorter side", "mm", 3, minimum=0),
        _CENTER,
    ],
    "hole": [
        ParamSchema("kind", "string", "plain, counterbore, countersink, tapped or insert", "", "plain"),
        ParamSchema("diameter", "number", "Diameter of the bore", "mm", 3.4, minimum=0.1),
        ParamSchema("depth", "number", "Depth from the face; 0 goes through the whole body", "mm", 0, minimum=0),
        ParamSchema("cb_diameter", "number", "Counterbore diameter; 1.8 x the bore when left out", "mm", None, minimum=0.1),
        ParamSchema("cb_depth", "number", "Counterbore depth; the bore diameter when left out", "mm", None, minimum=0.1),
        ParamSchema("cs_diameter", "number", "Countersink diameter at the face; 2 x the bore when left out", "mm", None, minimum=0.1),
        ParamSchema("cs_angle", "number", "Countersink angle, tip to tip", "deg", 90, minimum=30, maximum=150),
        ParamSchema("size", "string", "The screw it is for, such as M3. A label: it changes no geometry"),
    ],
    "text": [
        ParamSchema("text", "string", "What it says. A line break starts a new line", required=True),
        ParamSchema("letter_height", "number", "Height of a capital letter", "mm", 8, minimum=0.5),
        ParamSchema("depth", "number", "How far the letters stand out of the face at the origin, or with mode cut how deep they go in", "mm", 0.6, minimum=0.05),
        ParamSchema("font", "string", "plain, stencil (for cutting right through), slab, mono or script", "", "plain"),
        ParamSchema("align", "string", "left, center or right, for more than one line", "", "center"),
    ],
    "mounting_hole": [
        ParamSchema("radius", "number", "Hole radius", "mm", 2.2, minimum=0.1),
        ParamSchema("height", "number", "Hole depth/height", "mm", 10, minimum=0.1),
        ParamSchema("clearance", "number", "Tolerance clearance", "mm", 0.2, minimum=0),
        ParamSchema("cb_radius", "number", "Counterbore radius", "mm", 4.5, minimum=0),
        ParamSchema("cb_depth", "number", "Counterbore depth", "mm", 0.0, minimum=0),
        _CENTER,
    ],
    "connector": [
        ParamSchema("width", "number", "Tenon width", "mm", 10, minimum=0.5),
        ParamSchema("depth", "number", "Tenon depth", "mm", 8, minimum=0.5),
        ParamSchema("height", "number", "Tenon height above the seam", "mm", 8, minimum=0.5),
        ParamSchema("clearance", "number", "Socket-side press-fit clearance", "mm", 0.2, minimum=0),
        ParamSchema("fillet_r", "number", "Corner fillet radius, at most half the shorter side", "mm", 1.5, minimum=0),
        ParamSchema("socket", "boolean", "Make the mating pocket (use in cut mode) instead of the peg", "", False),
        _CENTER,
        ParamSchema("style", "string", "'socket' also selects a socket", "", ""),
    ],
    "revolve": [
        ParamSchema("points", "array", "Radial profile points [[radius,z],...]", "mm", None),
        ParamSchema("angle", "number", "Revolve angle in degrees", "deg", 360, minimum=1, maximum=360),
    ],
    "sketch": [
        ParamSchema("profile", "array", "2D profile (points or arc commands)", "mm", None),
        ParamSchema("profiles", "array", "Several closed loops [[[x,y],...],...]; nested by containment: even depth = material, odd depth = hole; loops apart = separate solids", "mm", None),
        ParamSchema("op", "string", "Operation: extrude or revolve", "", "extrude"),
        ParamSchema("amount", "number", "Extrude distance", "mm", 10.0),
        ParamSchema("angle", "number", "Revolve angle", "deg", 360.0),
        ParamSchema("plane", "dict|string", "Sketch plane (XY default) or dict with origin+normal", "", "XY"),
        ParamSchema("until", "dict", "Where the extrusion ends, instead of square: {origin, normal} in the same place as `plane`. The side the normal points to stays; give an amount that reaches past it", "", None),
    ],
    "loft": [
        ParamSchema("sections", "array", "Outlines from one end to the other, each a list of points [[x,y,z],...] or {plane, profile} as a sketch has them", "mm",
                    [[[-10, -10, 0], [10, -10, 0], [10, 10, 0], [-10, 10, 0]],
                     [[-5, -5, 20], [5, -5, 20], [5, 5, 20], [-5, 5, 20]]]),
        ParamSchema("ruled", "boolean", "Ruled surfaces between sections", "", False),
        _CENTER,
    ],
    "sweep": [
        ParamSchema("profile", "dict|array", "What goes along the path: points [[x,y,z],...], or {plane, profiles} as a sketch has them", "mm",
                    [[-2, -2, 0], [2, -2, 0], [2, 2, 0], [-2, 2, 0]]),
        ParamSchema("path", "dict|array", "The way it goes: points [[x,y,z],...], or {plane, profile} with an open outline; closed: true brings it back to its start", "mm",
                    [[0, 0, 0], [0, 0, 15], [10, 0, 25]]),
        ParamSchema("corner", "string", "What happens where the path turns a corner: sharp or round", "", "sharp"),
        _CENTER,
    ],
    # The HTTP contract gives import its own route; the scene also takes it as a feature.
    "import": [
        ParamSchema("source", "string", "STEP or mesh file, relative to the data folder and under projects/", "", None, required=True),
        ParamSchema("remesh_tris", "integer", "Triangle budget for a mesh", "", 6000, minimum=4),
        ParamSchema("hash", "string", "SHA-256 of the file", "", None),
    ],
    "mesh": [
        ParamSchema("source", "string", "A mesh file that was brought into the project, under imports/", "", None, required=True),
        ParamSchema("hash", "string", "SHA-256 of the file", "", None),
    ],
}

_UNITLESS = {"rib_count", "web_count", "cap_bottom", "cap_top", "nub_count", "nub_style",
             "nose_fraction", "tail_fraction"}
for _kind in ("grommet", "torpedo", "teardrop", "ogive", "airfoil", "light_bezel"):
    PRIMITIVE_PARAMS[_kind] = [ParamSchema(
        item["key"], "string" if isinstance(item["default"], str) else
        "integer" if isinstance(item["default"], int) else "number",
        item["label"], "%" if item["key"].endswith("_pct") else
        "deg" if item["key"].endswith("_deg") else
        "" if item["key"] in _UNITLESS else "mm", item["default"],
        minimum=item.get("min"), maximum=item.get("max"),
    ) for item in PARAMETRIC_SCHEMAS[_kind]]

MODIFIER_PARAMS: dict[str, list[ParamSchema]] = {
    "pushpull": [
        ParamSchema("distance", "number", "How far out of the part; less than 0 goes in", "mm", 0.0),
        ParamSchema("how", "string", "What the sides beside it do: follow lets them go on as they run, straight puts a bar on it", "", "straight"),
        ParamSchema("target", "dict", "The face, or {faces: [...]} for several", "", None, required=True),
    ],
    "fillet": [
        ParamSchema("size", "number", "Fillet radius. Also accepted as radius", "mm", 1.0, minimum=0.1),
        ParamSchema("only", "boolean", "Just the edges that are named. Left out, it goes on along those that run on from them without a corner", "", False),
        ParamSchema("target", "dict", "Edge selector (fingerprint or selector)", "", None, required=True),
    ],
    "chamfer": [
        ParamSchema("size", "number", "Chamfer distance. Also accepted as distance", "mm", 1.0, minimum=0.1),
        ParamSchema("size2", "number", "Another distance on the other side of the edge", "mm", None, minimum=0.01),
        ParamSchema("angle", "number", "Or the angle it goes down at from the side that size is measured on; 45 is alike on a square edge", "deg", None, minimum=1, maximum=89),
        ParamSchema("side", "array", "With size2 or angle: size is measured on the side of the edge that looks most this way", "", [0.0, 0.0, 1.0]),
        ParamSchema("only", "boolean", "Just the edges that are named. Left out, it goes on along those that run on from them without a corner", "", False),
        ParamSchema("target", "dict", "Edge selector (fingerprint or selector)", "", None, required=True),
    ],
    "shell": [
        ParamSchema("thickness", "number", "Wall thickness", "mm", 2, minimum=0.1),
        ParamSchema("target", "dict", "Face selector (fingerprint or selector)", "", None, required=True),
    ],
    "linear_pattern": [
        ParamSchema("count", "integer", "Pattern count", "", 2, minimum=1),
        ParamSchema("spacing", "number", "Spacing distance", "mm", 20.0),
        ParamSchema("direction", "array", "Direction vector", "", [1.0, 0.0, 0.0]),
    ],
    "circular_pattern": [
        ParamSchema("count", "integer", "How many, with the first one", "", 6, minimum=1),
        ParamSchema("angle", "number", "The whole turn; 360 is all the way round", "deg", 360, minimum=-360, maximum=360),
        ParamSchema("origin", "array", "A point on the axis", "mm", [0.0, 0.0, 0.0]),
        ParamSchema("axis", "array", "Axis vector", "", [0.0, 0.0, 1.0]),
    ],
    "mirror": [
        ParamSchema("origin", "array", "Plane origin", "mm", [0.0, 0.0, 0.0]),
        ParamSchema("normal", "array", "Plane normal", "", [1.0, 0.0, 0.0]),
        ParamSchema("combine", "boolean", "Fuse with original body", "", True),
    ],
    "reshape": [
        ParamSchema("by", "array", "How far every corner of the target goes", "mm", None),
        ParamSchema("to", "array", "Or where each of them goes, one place for each", "mm", None),
        ParamSchema("target", "dict", "{corners: [{at: [x, y, z]}, ...]}, in the body's own measure. An edge is its two corners, a side all of its own", "", None, required=True),
    ],
    "without": [ParamSchema("target", "dict", "The faces that go, {faces: [...]} for several: a round, a hole or a bump. The part closes over them", "", None, required=True),
                ParamSchema("whole", "boolean", "With a side of a hole or a bump all of its sides go", "", False)],
    "trim": [
        ParamSchema("origin", "array", "A point the cut goes through", "mm", [0.0, 0.0, 0.0]),
        ParamSchema("normal", "array", "The way to the side that stays", "", [0.0, 0.0, 1.0]),
    ],
    "resize": [
        ParamSchema("factor", "array", "How many times as large along X, Y and Z", "", None, required=True),
        ParamSchema("origin", "array", "The point that stays where it is", "mm", [0.0, 0.0, 0.0]),
    ],
    "lighten": [ParamSchema("triangles", "integer", "About how many triangles to keep", "", None, minimum=100, required=True)],
    "mend": [ParamSchema("crumbs", "number", "Loose bits up to this part of the largest piece go away", "%", 0, minimum=0, maximum=50)],
    "fill": [],
    "hollow": [
        ParamSchema("wall", "number", "Wall thickness", "mm", 2, minimum=0.4),
        ParamSchema("drain", "number", "Width of a hole in the bottom of each hollow; 0 for none", "mm", 0, minimum=0),
    ],
    "draft": [
        ParamSchema("angle", "number", "Draft angle in degrees", "deg", 3.0),
        ParamSchema("pull_dir", "array", "Pull direction vector", "", [0.0, 0.0, 1.0]),
        ParamSchema("neutral_origin", "array", "Neutral plane origin", "mm", [0.0, 0.0, 0.0]),
        ParamSchema("neutral_normal", "array", "Neutral plane normal", "", [0.0, 0.0, 1.0]),
        ParamSchema("target", "dict", "The face, or {faces: [...]} for several", "", None, required=True),
    ],
}


# ---------------------------------------------------------------------------
# the gate: refuse what is not known, by name
# ---------------------------------------------------------------------------
TRANSFORM_KEYS = ("pos", "rot", "scale", "mirror")
TARGET_KEYS = ("selector", "fingerprint", "sourceFeatureId", "topologyRef", "edges", "faces", "corners")
# Words people reach for that mean one of our keys.
_MEANS = {"translate": "pos", "translation": "pos", "position": "pos", "move": "pos", "offset": "pos",
          "location": "pos", "origin": "pos", "rotate": "rot", "rotation": "rot", "angle": "rot"}
# Other names for a size, by shape: (the parameter it becomes, how).
_SIDES = {"length": 0, "width": 1, "height": 2}
_BY_SIDES = {"box", "rounded_box", "wedge", "pyramid"}
_BY_DIAMETER = {"cylinder", "sphere", "half_sphere", "mounting_hole"}
_SAME_AS = {"fillet": {"radius": "size"}, "chamfer": {"distance": "size"}}
_CHOICES = {("sketch", "op"): ("extrude", "revolve"), ("pushpull", "how"): ("follow", "straight"), ("sweep", "corner"): ("sharp", "round"),
            ("hole", "kind"): ("plain", "counterbore", "countersink", "tapped", "insert"),
            ("text", "font"): ("plain", "stencil", "slab", "mono", "script"), ("text", "align"): ("left", "center", "right"),
            **{(kind, item["key"]): tuple(item["options"])
               for kind, schema in PARAMETRIC_SCHEMAS.items() for item in schema if "options" in item}}


def check_keys(given, allowed, what: str, noun: str = "key") -> None:
    """Refuse a key that `what` does not have, naming it and the allowed ones."""
    unknown = [str(key) for key in given if key not in allowed]
    if not unknown:
        return
    names = ", ".join(repr(key) for key in unknown)
    guess = _MEANS.get(unknown[0]) if _MEANS.get(unknown[0]) in allowed else None
    guess = guess or next(iter(difflib.get_close_matches(unknown[0], [str(a) for a in allowed], n=1)), None)
    takes = ", ".join(str(a) for a in allowed)
    raise InputError(
        f"{what} has no {noun} {names}. It takes {takes}.",
        hint=f"Use {guess!r} instead of {unknown[0]!r}." if guess else f"Use only these: {takes}.",
    )


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def vector(value, what: str, length: int = 3) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != length or not all(is_number(v) for v in value):
        raise InputError(f"{what} must be a list of {length} numbers, not {value!r}")
    return list(value)


def check_transform(transform) -> dict:
    """{pos, rot, scale, mirror} with nothing else in it. `rot` as a plain [x, y, z] list of
    degrees is stored as {x, y, z}, the form the kernel step reads."""
    if transform is None:
        return {}
    if not isinstance(transform, dict):
        raise InputError(f"transform must be an object such as {{\"pos\": [10, 0, 0]}}, not {transform!r}")
    check_keys(transform, TRANSFORM_KEYS, "transform")
    out = dict(transform)
    if out.get("pos") is not None:
        out["pos"] = vector(out["pos"], "transform pos")
    rot = out.get("rot")
    if isinstance(rot, (list, tuple)):
        out["rot"] = dict(zip("xyz", vector(rot, "transform rot")))
    elif isinstance(rot, dict):
        check_keys(rot, ("x", "y", "z", "axis", "angle_deg", "origin"), "transform rot")
        if any(key in rot for key in "xyz") and any(key in rot for key in ("axis", "angle_deg")):
            raise InputError("transform rot has both forms of an angle",
                             hint="Give x, y, z in degrees, or axis with angle_deg, not both.")
        for key in ("axis", "origin"):
            if rot.get(key) is not None:
                vector(rot[key], f"transform rot {key}")
        if rot.get("axis") is not None and not any(rot["axis"]):
            raise InputError("transform rot axis has no direction: it is [0, 0, 0]")
        for key in ("x", "y", "z", "angle_deg"):
            if rot.get(key) is not None and not is_number(rot[key]):
                raise InputError(f"transform rot {key} must be a number of degrees, not {rot[key]!r}")
    elif rot is not None:
        raise InputError(f"transform rot must be [x, y, z] in degrees, or an axis with angle_deg, not {rot!r}")
    if out.get("scale") is not None and (not is_number(out["scale"]) or out["scale"] <= 0):
        raise InputError(f"transform scale must be one number above 0, not {out['scale']!r}")
    if out.get("mirror") is not None and not all(vector(out["mirror"], "transform mirror")):
        raise InputError("transform mirror must be three numbers, each 1 or -1")
    return out


def _checked(kind: str, spec: ParamSchema, value):
    """One parameter's value, checked against its row in the table."""
    name = f"{kind} {spec.name}"
    if spec.type in ("number", "integer"):
        if not is_number(value):
            raise InputError(f"{name} must be a number, not {value!r}")
        if spec.type == "integer":
            if value != int(value):
                raise InputError(f"{name} must be a whole number, not {value!r}")
            value = int(value)
        limits = spec.type == "integer" or spec.units == "deg"
        if spec.minimum is not None and value < spec.minimum and (limits or value <= 0):
            # The minimum of a length is where the screen's slider starts. The kernel only needs
            # it to be above 0.
            low = f"at least {spec.minimum:g}" if limits or spec.minimum == 0 else "more than 0"
            raise InputError(f"{name} must be {low}{' ' + spec.units if spec.units else ''}, not {value:g}")
        if spec.maximum is not None and value > spec.maximum:
            raise InputError(f"{name} must be at most {spec.maximum:g}, not {value:g}")
    elif spec.type == "boolean":
        if value not in (True, False):
            raise InputError(f"{name} must be true or false, not {value!r}")
    elif spec.type == "string":
        if not isinstance(value, str):
            raise InputError(f"{name} must be text, not {value!r}")
        choices = _CHOICES.get((kind, spec.name))
        if choices and value not in choices:
            raise InputError(f"{name} must be one of {', '.join(choices)}, not {value!r}")
    elif spec.name in ("size", "center", "direction", "origin", "normal", "pull_dir",
                       "neutral_origin", "neutral_normal", "factor", "by"):
        value = vector(value, name)
        if spec.name in ("size", "factor") and min(value) <= 0:
            raise InputError(f"{name} must be three numbers above 0{' mm' if spec.name == 'size' else ''}, not {value!r}")
    elif spec.name == "until":
        if not isinstance(value, dict):
            raise InputError(f"{name} must be a plane, {{origin, normal}}, not {value!r}")
        check_keys(value, ("origin", "normal"), name)
        value = {key: vector(value.get(key, [0.0, 0.0, 0.0]), f"{name} {key}") for key in ("origin", "normal")}
        if not any(value["normal"]):
            raise InputError(f"{name} needs a normal that points somewhere")
    elif spec.name == "to" and isinstance(value, (list, tuple)) and value:
        value = [vector(one, name) for one in value]
    elif spec.type == "array" and (not isinstance(value, (list, tuple)) or not value):
        raise InputError(f"{name} must be a list of points, not {value!r}")
    elif spec.type == "dict|array" and (not isinstance(value, (dict, list, tuple)) or not value):
        raise InputError(f"{name} must be a list of points or an outline on a plane, not {value!r}")
    elif spec.type == "dict|string" and not isinstance(value, (dict, str)):
        raise InputError(f"{name} must be a plane name or an object, not {value!r}")
    return value


def _one_way(kind: str, params: dict, used: str, instead: str) -> None:
    if instead in params:
        raise InputError(f"{kind} was given both {instead!r} and {used!r}",
                         hint=f"Give {instead!r} or {used!r}, not both.")


def check_params(kind: str, params, current: dict | None = None) -> dict:
    """`params` in the kernel's own names, or an InputError that says what is wrong with them.

    `current` is what the feature already has when this is a change, so `{"width": 50}` on a box
    can keep its length and height."""
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise InputError(f"{kind} params must be an object, not {params!r}")
    schema = {spec.name: spec for spec in PRIMITIVE_PARAMS.get(kind) or MODIFIER_PARAMS.get(kind) or []
              if spec.name != "target"}
    out = dict(params)
    if kind in _BY_SIDES and any(key in out for key in _SIDES):
        given = [key for key in _SIDES if key in out]
        _one_way(kind, out, given[0], "size")
        size = list((current or {}).get("size") or [])
        if len(given) < 3 and len(size) != 3:
            missing = ", ".join(key for key in _SIDES if key not in out)
            raise InputError(f"{kind} needs length, width and height together; {missing} is missing",
                             hint="Give all three, or size as [length, width, height].")
        size = size if len(size) == 3 else [0, 0, 0]
        for key in given:
            size[_SIDES[key]] = _checked(kind, ParamSchema(key, "number", units="mm", minimum=0.1), out.pop(key))
        out["size"] = size
    if kind in _BY_DIAMETER and "diameter" in out:
        _one_way(kind, out, "diameter", "radius")
        out["radius"] = _checked(kind, ParamSchema("diameter", "number", units="mm", minimum=0.1),
                                 out.pop("diameter")) / 2
    for word, name in _SAME_AS.get(kind, {}).items():
        if word in out:
            _one_way(kind, out, word, name)
            out[name] = out.pop(word)
    # A leading underscore is GaryCAD's own bookkeeping (a group's children, a bake's origin).
    allowed = [*schema, *(_SIDES if kind in _BY_SIDES else ()),
               *(["diameter"] if kind in _BY_DIAMETER else ()), *_SAME_AS.get(kind, {})]
    check_keys([key for key in out if not str(key).startswith("_") and key not in ("baked", "split_from")],
               allowed, kind, "parameter")
    for key, value in out.items():
        if value is None and key in schema and schema[key].default is None and not schema[key].required:
            continue      # cleared: back to what the kernel works out
        if key in schema:
            out[key] = _checked(kind, schema[key], value)
    merged = {**(current or {}), **out}
    for key, spec in schema.items():
        if spec.required and not merged.get(key):
            raise InputError(f"{kind} needs {key!r}: {spec.description[0].lower() + spec.description[1:]}")
    _check_together(kind, merged, schema)
    return out


def _check_together(kind: str, params: dict, schema: dict) -> None:
    """Sizes that are each fine and impossible together. The kernel used to shrink one of them
    without a word."""
    def value(name):
        return params.get(name, schema[name].default)
    if kind == "circular_pattern" and not value("angle"):
        raise InputError("circular_pattern angle must not be 0", hint="Give 360 for all the way round.")
    for name in ("direction", "axis", "normal"):
        if name in schema and not any(value(name)):
            raise InputError(f"{kind} {name} must point somewhere, not {value(name)!r}")
    if kind == "reshape" and bool(value("by")) == bool(value("to")):
        raise InputError("reshape needs by, how far the corners go, or to, a place for each of them, and not both")
    if kind == "chamfer" and value("size2") and value("angle"):
        raise InputError("chamfer takes size2 or angle, and not both")
    if kind == "chamfer" and not any(value("side")):
        raise InputError("chamfer side must point somewhere", hint="Give the way a side of the edge looks, such as [0, 0, 1].")
    if kind == "tube" and value("inner_r") >= value("outer_r"):
        raise InputError(f"tube inner_r ({value('inner_r'):g}) must be smaller than outer_r ({value('outer_r'):g})")
    if kind == "torus" and value("minor_r") >= value("major_r"):
        raise InputError(f"torus minor_r ({value('minor_r'):g}) must be smaller than major_r ({value('major_r'):g})")
    if kind == "rounded_box" and value("radius") * 2 >= min(value("size")[:2]):
        raise InputError(f"rounded_box radius ({value('radius'):g}) must be less than half its shorter side "
                         f"({min(value('size')[:2]):g})")
    if kind == "hole":
        hole = hole_sizes(params)
        for name, what in (("cb_diameter", "counterbore"), ("cs_diameter", "countersink")):
            if hole["kind"] == what and hole[name] <= hole["diameter"]:
                raise InputError(f"hole {name} ({hole[name]:g}) must be larger than its diameter ({hole['diameter']:g})")
        deep = hole["cb_depth"] if hole["kind"] == "counterbore" else hole["cs_depth"] if hole["kind"] == "countersink" else 0
        if 0 < hole["depth"] <= deep:
            raise InputError(f"hole depth ({hole['depth']:g}) must be more than the {deep:g} mm its {hole['kind']} takes")
    if kind == "text" and not value("text").strip():
        raise InputError("text needs at least one letter")
    if kind == "text" and len(value("text")) > 500:
        raise InputError(f"text can have at most 500 letters, not {len(value('text'))}", hint="Put the rest in another step.")
    if kind == "cone" and not (value("radius1") or value("radius2")):
        raise InputError("cone needs radius1 or radius2 above 0")


def hole_sizes(params: dict) -> dict:
    """Every size of a hole, with the ones left out filled in from the bore."""
    diameter = params.get("diameter") or 3.4
    out = {"kind": params.get("kind") or "plain", "diameter": diameter, "depth": params.get("depth") or 0,
           "cb_diameter": params.get("cb_diameter") or round(diameter * 1.8, 3), "cb_depth": params.get("cb_depth") or diameter,
           "cs_diameter": params.get("cs_diameter") or diameter * 2, "cs_angle": params.get("cs_angle") or 90}
    out["cs_depth"] = (out["cs_diameter"] - diameter) / 2 / math.tan(math.radians(out["cs_angle"] / 2))
    return out


def aims(target) -> list[dict]:
    """Every face, edge or corner of a target. Most have one, a round edge has several, and so may a draft or a pull."""
    target = target or {}
    return next((target[key] for key in ("edges", "faces", "corners") if isinstance(target.get(key), list)), [target])


def check_target(kind: str, target) -> dict | None:
    """The face or edges a modifier acts on."""
    needs = any(spec.name == "target" for spec in MODIFIER_PARAMS.get(kind, []))
    if not needs:
        if target:
            raise InputError(f"{kind} takes no target")
        return None
    if kind == "reshape":
        corners = target.get("corners") if isinstance(target, dict) else None
        if not isinstance(corners, list) or not corners or not all(isinstance(one, dict) and "at" in one for one in corners):
            raise InputError("reshape needs a target: the corners it moves", hint='Give target as {"corners": [{"at": [x, y, z]}]}, with the place of each corner.')
        check_keys(target, ("corners",), "reshape target")
        return {"corners": [{"at": vector(one["at"], "reshape corner")} for one in corners]}
    what = "edge" if kind in ("fillet", "chamfer") else "face"
    if not isinstance(target, dict) or not target:
        raise InputError(f"{kind} needs a target: the {what} it acts on",
                         hint=f"Give target as {{\"selector\": \"{what[0]}3\"}}, with an id from the part's {what} list.")
    check_keys(target, TARGET_KEYS, f"{kind} target")
    if "faces" in target and kind not in ("draft", "pushpull", "without"):
        raise InputError(f"{kind} works on one face", hint="Make one step for each.")
    entries = aims(target)
    if not entries:
        raise InputError(f"{kind} needs at least one {what}")
    for entry in entries:
        if not isinstance(entry, dict):
            raise InputError(f"{kind} target must name each {what} with an object, not {entry!r}")
        check_keys(entry, TARGET_KEYS, f"{kind} target")
        if not (entry.get("selector") or entry.get("fingerprint") or entry.get("topologyRef")):
            raise InputError(f"{kind} target names no {what}: give a selector or a fingerprint")
        fingerprint = entry.get("fingerprint")
        if fingerprint is not None and not isinstance(fingerprint, dict):
            raise InputError(f"{kind} target fingerprint must be an object, not {fingerprint!r}")
        if fingerprint and fingerprint.get("center") is not None:
            vector(fingerprint["center"], f"{kind} target center")
    return target


def check_mode(mode) -> str:
    if mode not in BOOL_MODE:
        raise InputError(f"unknown combine mode {mode!r}: use {', '.join(BOOL_MODE)}")
    return mode


def feature_input(kind, *, params=None, transform=None, mode=None, target=None,
                  current: dict | None = None) -> dict:
    """The gate every new or changed feature passes. Returns {params, transform, mode, target} in
    the kernel's own names. Refuses, by name, whatever would otherwise be dropped."""
    if kind not in PRIMITIVES and kind not in MODIFIERS and kind not in JOINTS:
        known = sorted((PRIMITIVES | MODIFIERS) - {"group", "script"})
        close = difflib.get_close_matches(str(kind), known, n=1)
        raise InputError(f"there is no shape or tool called {kind!r}",
                         hint=f"Did you mean {close[0]!r}?" if close else f"Use one of: {', '.join(known)}.")
    transform = check_transform(transform)
    if mode is not None:
        check_mode(mode)
    if kind in MODIFIERS:
        if transform:
            raise InputError(f"{kind} acts on the part and takes no transform",
                             hint="Move the shape itself, or leave transform out.")
        if mode not in (None, "add"):
            raise InputError(f"{kind} acts on the part and takes no mode")
    if kind == "hole":
        # "add" is what the older doors send when nobody chose. A hole is never anything but cut out.
        if mode == "intersect":
            raise InputError("a hole is always cut out, so its mode cannot be 'intersect'", hint="Leave mode out.")
        mode = "cut" if mode or current is None else None
    if kind in ("group", "joint"):
        params = dict(params or {})   # built by group_features / add_joint, which check their own
    else:
        params = check_params(kind, params, current)
    if current is None:
        target = check_target(kind, target) if kind in MODIFIERS else target
        if target and kind in PRIMITIVES:
            raise InputError(f"{kind} is a shape of its own and takes no target")
    return {"params": params, "transform": transform, "mode": mode, "target": target}


def feature_warnings(kind, params, transform) -> list[str]:
    """What a stored feature carries that GaryCAD does not understand. The file still opens."""
    found = []
    try:
        check_keys(transform or {}, TRANSFORM_KEYS, "transform")
    except InputError as exc:
        found.append(str(exc))
    schema = PRIMITIVE_PARAMS.get(kind) or MODIFIER_PARAMS.get(kind)
    if schema:
        try:
            check_keys([key for key in params or {} if not key.startswith("_") and key not in ("baked", "split_from")],
                       [spec.name for spec in schema], kind, "parameter")
        except InputError as exc:
            found.append(str(exc))
    return found
