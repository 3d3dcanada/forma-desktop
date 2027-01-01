"""Draw the pictures of the Add list, one for each shape, ready-made part and family of bought hardware. The makers have
theirs from maker-pictures.mjs, which takes them in the studio itself.

Run from the repository root when a shape or a family is added:
    .venv/bin/python studio/scripts/add-pictures.py [name ...]
It writes studio/apps/web/public/assets/add/{shapes,holes,joints,letters,hardware}/*.webp. A file of the parts library that is still a
git-lfs pointer is fetched first."""
import json, subprocess, sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from forma_cad import catalogue, geometry  # noqa: E402
from forma_cad.scene import Feature, _build_primitive  # noqa: E402
from forma_mcp import picture  # noqa: E402

OUT = ROOT / "studio/apps/web/public/assets/add"
PARTS = ROOT / "domains/marine/parts"
SIZE = (192, 144)
COLOUR = (150, 176, 204)
# The middle size of a family is a fair picture of it, except here, where another one shows more.
SHOWN = {"hardware/3d3d-3d3d-enclosure": "junction_box", "hardware/3d3d-3d3d-plane": "wing_body", "hardware/3d3d-3d3d-rigging": "deadeye_round"}


def build(kind, params):
    return _build_primitive(Feature(id="one", type=kind, params=params))


def studio_list(file, value):
    """A list out of the studio's own source, so the pictures show what a person gets."""
    code = f"import('./studio/apps/web/src/doc/{file}.ts').then((from)=>console.log(JSON.stringify({value})))"
    hook = "import{registerHooks}from'node:module';registerHooks({resolve(s,c,n){return n(/^\\.\\.?\\/[^.]+$/.test(s)?s+'.ts':s,c)}})"
    return json.loads(subprocess.run(["node", "--import", "data:text/javascript," + hook, "-e", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout)


def shapes():
    for shape in studio_list("shapes", "from.SHAPES.map((s)=>({type:s.type,script:s.script,params:s.script?null:from.firstParams(s)}))"):
        if shape.get("script"):
            space: dict = {}
            exec(shape["script"], space)  # our own text, from studio/apps/web/src/doc
            yield f"shapes/{shape['type']}", lambda space=space: space["gen_step"]().wrapped
        else:
            yield f"shapes/{shape['type']}", lambda shape=shape: build(shape["type"], shape["params"])
    for part in catalogue.PARAMETRIC_CATALOG:
        params = {p["key"]: p["default"] for p in part["params"]}
        yield f"shapes/{part['type']}", lambda part=part, params=params: build(part["type"], params)


def joints():
    for joint in studio_list("joints", "from.JOINTS"):
        space: dict = {}
        exec(joint["script"], space)  # our own text
        yield joint["picture"], lambda space=space: space["gen_step"]().wrapped


def letters():
    first = studio_list("shapes", "from.firstParams(from.SHAPES.find((s)=>s.type==='text'))")
    for font in ("plain", "stencil", "slab", "mono", "script"):
        yield f"letters/{font}", lambda font=font: build("text", {**first, "text": "Ab", "font": font})


def holes():
    """A block that is cut open through the middle of the hole, so that what is inside is seen. The keyhole, the slot and the hex are seen from above."""
    from build123d import Align, Box, Cone, Cylinder, Pos, RegularPolygon, SlotOverall, extrude
    down = (Align.CENTER, Align.CENTER, Align.MAX)

    def cut(tool, whole=False):
        block = Box(26, 22, 14, align=down) if whole else Pos(0, 11, 0) * Box(26, 22, 14, align=(Align.CENTER, Align.CENTER, Align.MAX))
        return (block - tool).wrapped
    through, flat = Cylinder(2.8, 14, align=down), lambda sketch, deep: extrude(sketch, -deep)
    yield from {
        "holes/screw": lambda: cut(through), "holes/cable": lambda: cut(Cylinder(5, 14, align=down)), "holes/tapped": lambda: cut([Cylinder(2.3, 14, align=down), *(Pos(0, 0, -z) * Cylinder(2.8, 0.7, align=down) for z in (1, 2.4, 3.8, 5.2, 6.6, 8, 9.4, 10.8, 12.2))]),
        "holes/countersunk": lambda: cut([through, Cone(2.8, 6, 3.2, align=down)]), "holes/counterbored": lambda: cut([through, Cylinder(5, 5.5, align=down)]),
        "holes/nut": lambda: cut([Cylinder(2.3, 14, align=down), flat(RegularPolygon(5, 6, major_radius=True), 5)]), "holes/insert": lambda: cut([Cylinder(3.4, 10, align=down), Cone(3.4, 4, 1, align=down)]),
        "holes/magnet": lambda: cut(Cylinder(7, 5, align=down)), "holes/slot": lambda: cut(flat(SlotOverall(18, 6), 14), True), "holes/hex": lambda: cut(flat(RegularPolygon(6, 6, major_radius=True), 14), True),
        "holes/keyhole": lambda: cut(flat(Pos(0, 2) * SlotOverall(14, 4.6, rotation=90), 14) + Pos(0, -4, 0) * Cylinder(4.6, 14, align=down), True),
    }.items()


def hardware():
    manifest = json.loads((PARTS / "manifest.json").read_text())
    families: dict = {}
    for part in manifest["parts"]:
        families.setdefault((part["category"], part["family"]), []).append(part)
    for (category, family), parts in families.items():
        name = f"hardware/{category}-{family}"
        steps = [p for p in parts if (p.get("file") or p["id"] + ".step").endswith((".step", ".stp"))]
        one = next((p for p in steps if p["id"] == SHOWN.get(name)), steps[len(steps) // 2] if steps else None)
        if one:
            path = PARTS / category / (one.get("file") or one["id"] + ".step")
            yield name, lambda path=path: load(path)


def load(path: Path):
    if path.read_bytes()[:12] == b"version http":
        subprocess.run(["git", "lfs", "pull", f"--include={path.relative_to(ROOT)}"], cwd=ROOT, check=True, capture_output=True)
    return geometry.load_shape(str(path))


def save(shape, path: Path):
    view = picture.draw(picture.mesh_of_shape(shape), (-52, 30), SIZE, margin=0.06, colours=[COLOUR])
    big, seen = view.image.astype(float), view.triangle != -1
    s, (w, h) = picture.SUPERSAMPLE, SIZE
    inked = (big != np.asarray(picture.BACKGROUND)).any(axis=2) | seen  # the outline reaches a pixel outside the part
    cover = inked.reshape(h, s, w, s).mean(axis=(1, 3))
    colour = (big * inked[:, :, None]).reshape(h, s, w, s, 3).sum(axis=(1, 3)) / np.maximum(1, inked.reshape(h, s, w, s).sum(axis=(1, 3)))[:, :, None]
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.dstack([colour, cover * 255]).clip(0, 255).astype(np.uint8), "RGBA").save(path, quality=82, method=6)


def main(wanted):
    failed = []
    for name, make in [*shapes(), *holes(), *joints(), *letters(), *hardware()]:
        if wanted and not any(name == one or name.startswith(one + "/") for one in wanted):
            continue
        try:
            save(make(), OUT / f"{name}.webp")
        except Exception as error:  # say which ones, after the others are drawn
            failed.append(f"{name}: {error}")
    print("\n".join(failed) or "all drawn")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
