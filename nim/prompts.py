"""GaryCAD NIM — System prompt builder for build123d code generation."""

import json
import os
import re

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Post re-baseline the CAD reference lives under skills/cad/; keep the old
# engine/ path as a fallback so a future restructure can't silently drop it.
_REFERENCE_CANDIDATES = [
    os.path.join(GARY_ROOT, "skills", "cad", "references", "build123d-modeling.md"),
    os.path.join(GARY_ROOT, "engine", "cad", "references", "build123d-modeling.md"),
]
REFERENCE_PATH = next((p for p in _REFERENCE_CANDIDATES if os.path.exists(p)), _REFERENCE_CANDIDATES[0])
MARINE_DATA_DIR = os.path.join(GARY_ROOT, "domains", "marine", "data")

MARINE_KEYWORDS = [
    "marine", "boat", "waterproof", "ip65", "ip67", "ip68",
    "gasket", "mast", "hull", "deck", "bilge", "through-hull",
    "stanchion", "cleat", "fairlead", "winch", "rigging",
    "uv", "salt", "corrosion", "asa", "cable gland",
]

BASE_SYSTEM = """You are a build123d CAD code generator for GaryCAD, a text-to-CAD platform.

Your output must be a complete Python module defining a `gen_step()` function that returns a valid Solid or Compound.

RULES:
1. Import from build123d at the top of the file.
2. Put every size at the top of the file, above gen_step(), one to a line, each with a short label:
   `wall = 3  # Wall thickness`. The person changes those in GaryCAD. Use the names in the geometry.
3. Use `def gen_step():` as the entry point. Return the final solid.
4. Do not hardcode output paths. The CLI handles file output.
5. Use BuildPart context for solid modeling.
6. Label all exported parts: `part.label = "name"`
7. Coordinate system: XY base plane, +Z up, origin at part center.
8. Units: millimeters.
9. State the target before the code, as the first two lines of the file, computed from the
   specification (add the solids, subtract every hole and pocket):
   `# EXPECTED_BBOX_MM: <x> x <y> x <z>`
   `# EXPECTED_VOLUME_MM3: <volume>`
   GaryCAD measures the finished part against these two lines and rejects a mismatch, so a
   part that runs without error but has a missing hole is not accepted.

TOPOLOGY:
- Box for rectangular blocks/plates
- Cylinder for bosses, rods, holes
- Use fillet/chamfer for edge treatments
- Use Hole() for through-holes and blind holes
- Use CounterBoreHole/CounterSinkHole for fastener holes
- Shell for hollow enclosures
- Letters go on last, on a flat face of the finished part, with GaryCAD's own fonts:
  `from garycad import text_on` and
  `body = text_on(body, face=body.faces().sort_by(Axis.Z)[-1], text="LID", at=(0, 0), height=8, depth=0.6)`
  (engraved; `raised=True` stands out; `at` is from the middle of the face)

COMMON PATTERNS:
```python
from build123d import *

width = ...  # Width, the number that was asked for
depth = ...  # Depth
height = ...  # Height

def gen_step():
    with BuildPart() as part:
        Box(width, depth, height)
        # features...
    part.part.label = "part_name"
    return part.part
```

AVOID:
- Fillet radius larger than edge geometry
- Open sketch profiles
- Hardcoded file paths
- Returning wires or faces instead of solids

OUTPUT FORMAT:
Return ONLY the Python code. No markdown fences. No explanations.
"""

CHEAT_SHEET = """## Build123d Cheat Sheet (for small local models)

ALWAYS use `from build123d import *`.

ENTRY POINT: `def gen_step():` returns Solid or Compound.
LABEL: `part.label = "name"` on the final solid before returning.
CONTEXT: `with BuildPart() as part:` — do all solid ops inside this.
RETURN: `return part.part` (unwrap from context).

EXTRUDE: `extrude(amount=H)` — inside BuildSketch.
HOLE: `Hole(radius=r, depth=d, mode=Mode.SUBTRACT)` — inside BuildPart.
FILLET: `fillet(edge_or_edges, radius=r)` — reduce r if it fails.
CHAMFER: `chamfer(edge_or_edges, length=r)`.

SUBTRACT: `solid1 - solid2` (boolean cut).
UNION: `solid1 + solid2` (boolean fuse).
INTERSECT: `solid1 & solid2`.

PLANES: `Plane.XY`, `Plane.XZ`, `Plane.YZ`.
ALIGN (Box/Cylinder): `Align.CENTER`, `Align.MIN`, `Align.MAX` per axis.
LOCATION: `Location((x, y, z))` to move shapes.

MULTI-HOLE PATTERN: use `with Locations(...): Hole(...)` inside BuildPart.
FILLET ORDER: do AFTER subtractive features, BEFORE returning.
SKETCH: `with BuildSketch(Plane): make_face(); extrude(amount=...)` — profile must be closed.
"""

FEW_SHOT_EXAMPLES = """## Few-Shot Examples (GaryCAD working parts)

EXAMPLE 1 — Wheel disc with center bore:
```python
from build123d import *

diameter = 22  # Wheel diameter
thickness = 8  # Thickness
bore = 4.35  # Bore diameter

def gen_step():
    with BuildPart() as part:
        Cylinder(radius=diameter / 2, height=thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
        Hole(radius=bore / 2)
    part.part.label = "wheel"
    return part.part
```

EXAMPLE 2 — Bracket plate with 4 mounting holes:
```python
from build123d import *

width = 40  # Width
depth = 40  # Depth
thickness = 5  # Thickness
hole_diameter = 4  # Hole diameter
offset = 10  # Hole to edge

def gen_step():
    with BuildPart() as part:
        Box(width, depth, thickness, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0, 0, thickness)):
            with GridLocations(width - 2 * offset, depth - 2 * offset, 2, 2):
                Hole(radius=hole_diameter / 2)
    part.part.label = "bracket"
    return part.part
```

EXAMPLE 3 — Gasket frame (boolean difference):
```python
from build123d import *

width = 60  # Width
depth = 40  # Depth
thickness = 2  # Thickness
frame = 5  # Frame width

def gen_step():
    outer = Box(width, depth, thickness)
    inner = Box(width - 2 * frame, depth - 2 * frame, thickness + 1)
    result = outer - inner
    result.label = "gasket"
    return result
```

EXAMPLE 4 — Curved surface with revolve:
```python
from build123d import *

bottom = 83  # Diameter at the bottom
top = 80  # Diameter at the top
bore = 51  # Bore diameter
height = 12  # Height
wall = 2  # Wall thickness

def gen_step():
    profile = [
        (bottom / 2, 0), (top / 2, height), (bore / 2, height),
        (bore / 2, height - wall), (top / 2 - wall, height - wall), (bottom / 2 - wall, 0),
    ]
    with BuildPart() as bp:
        with BuildSketch(Plane.XZ) as sk:
            with BuildLine():
                Polyline(profile, close=True)
            make_face()
        revolve(axis=Axis.Z)
    body = bp.part
    body.label = "bezel"
    return body
```
"""


# Of the reference, what a part to be printed has no use for. Every request pays for every word of this text.
NOT_SENT = ("Contents", "Colour and materials")


def _reference(text):
    """The reference without its opening and without those sections, by their headings."""
    sections = re.split(r"(?m)^(?=## )", text)[1:]
    return "".join(part for part in sections if part[3:].splitlines()[0].strip() not in NOT_SENT)


def for_model(text, provider):
    """The fixed text for the one that reads it: a small model on this computer gets the cheat sheet too."""
    return f"{text}\n{CHEAT_SHEET}" if provider == "ollama" else text


def build_system_prompt(description=""):
    parts = [BASE_SYSTEM]
    parts.append(FEW_SHOT_EXAMPLES)

    ref_path = REFERENCE_PATH
    if os.path.exists(ref_path):
        with open(ref_path) as f:
            ref_content = _reference(f.read())
        parts.append(f"\n## build123d Reference\n\n{ref_content}")

    if description and _needs_marine_context(description):
        marine_context = _load_marine_context(description)
        if marine_context:
            parts.append(f"\n## Marine Domain Context\n\n{marine_context}")

    if description and _needs_fastener_context(description):
        parts.append(FASTENER_CONTEXT)

    return "\n".join(parts)


FASTENER_KEYWORDS = ["screw", "bolt", "nut", "washer", "fastener", "bearing", "thread", "tapped",
                     "m3", "m4", "m5", "m6", "m8", "m10", "m12", "shcs", "countersunk", "din912", "iso4762"]

# WO-117: modelled hardware from bd_warehouse (Apache-2.0, build123d's own author) instead of a
# cylinder pretending to be a screw. Constructor signatures are exact for bd_warehouse 0.3.0.
FASTENER_CONTEXT = """
## Modelled hardware (bd_warehouse, installed)

Never draw a screw, nut, washer or bearing as a cylinder. Import the real part:

```python
from bd_warehouse.fastener import SocketHeadCapScrew, CounterSunkScrew, HexHeadScrew, HexNut, PlainWasher
from bd_warehouse.bearing import SingleRowDeepGrooveBallBearing
from bd_warehouse.thread import IsoThread

screw = SocketHeadCapScrew(size="M6-1", length=20, fastener_type="iso4762")   # size = "M<nominal>-<pitch>"
csk = CounterSunkScrew(size="M4-0.7", length=12, fastener_type="iso10642")
nut = HexNut(size="M6-1", fastener_type="iso4032")
washer = PlainWasher(size="M6", fastener_type="iso7089")
bearing = SingleRowDeepGrooveBallBearing(size="M8-22-7", bearing_type="SKT")   # bore-OD-width mm (608)
thread = IsoThread(major_diameter=10, pitch=1.5, length=30, external=True)
```

Coarse pitches: M3-0.5, M4-0.7, M5-0.8, M6-1, M8-1.25, M10-1.5, M12-1.75. Place hardware
inside `with BuildPart()` under `with Locations(...)`, or build it separately and fuse.
For a printed part the hardware is usually bought: model the CLEARANCE HOLE (M6 close fit
6.4 mm, M8 8.4 mm, M4 4.3 mm, M3 3.2 mm) and the counterbore (ISO 4762 M6 head Ø10.22 x 6
deep) and keep the fastener as its own solid. Use `gary_lookup` category `fastener-model`
for any other size.
"""


def _needs_fastener_context(description):
    desc_lower = description.lower()
    return any(kw in desc_lower for kw in FASTENER_KEYWORDS)


def _needs_marine_context(description):
    desc_lower = description.lower()
    return any(kw in desc_lower for kw in MARINE_KEYWORDS)


def _load_marine_context(description):
    if not os.path.isdir(MARINE_DATA_DIR):
        return ""

    sections = []
    desc_lower = description.lower()

    material_keywords = ["asa", "petg", "pa-cf", "tpu", "pet-cf", "nylon"]
    if any(kw in desc_lower for kw in material_keywords + ["material", "uv", "marine"]):
        mat_path = os.path.join(MARINE_DATA_DIR, "materials.json")
        if os.path.exists(mat_path):
            with open(mat_path) as f:
                data = json.load(f)
            sections.append("### Materials\n" + json.dumps(data.get("materials", [])[:5], indent=2))

    if any(kw in desc_lower for kw in ["gasket", "ip65", "ip67", "ip68", "waterproof", "seal"]):
        gasket_path = os.path.join(MARINE_DATA_DIR, "gasket-specs.json")
        if os.path.exists(gasket_path):
            with open(gasket_path) as f:
                data = json.load(f)
            sections.append("### Gasket Specs\n" + json.dumps(data, indent=2))

    if any(kw in desc_lower for kw in ["fastener", "screw", "bolt", "nut", "m3", "m4", "m5"]):
        fast_path = os.path.join(MARINE_DATA_DIR, "metric-fasteners.json")
        if os.path.exists(fast_path):
            with open(fast_path) as f:
                data = json.load(f)
            summary = {k: v[:2] if isinstance(v, list) else v for k, v in data.items()}
            sections.append("### Fastener Reference\n" + json.dumps(summary, indent=2))

    if any(kw in desc_lower for kw in ["cable", "gland", "wire entry"]):
        cg_path = os.path.join(MARINE_DATA_DIR, "cable-glands.json")
        if os.path.exists(cg_path):
            with open(cg_path) as f:
                data = json.load(f)
            sections.append("### Cable Glands\n" + json.dumps(data, indent=2))

    if any(kw in desc_lower for kw in ["insert", "heat-set", "threaded insert"]):
        ins_path = os.path.join(MARINE_DATA_DIR, "heat-set-inserts.json")
        if os.path.exists(ins_path):
            with open(ins_path) as f:
                data = json.load(f)
            sections.append("### Heat-Set Inserts\n" + json.dumps(data.get("inserts", [])[:5], indent=2))

    return "\n\n".join(sections)
