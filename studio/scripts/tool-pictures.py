"""Draw the moving pictures that show what a tool of the bar does: four frames side by side for each name in ui/tips.ts.

Run from the repository root when a tool is added or changed:
    .venv/bin/python studio/scripts/tool-pictures.py [name ...]
It writes studio/apps/web/public/assets/tools/*.webp."""
import re
import sys
from pathlib import Path

import numpy as np
from build123d import (Align, Axis, Box, Circle, Cone, Cylinder, Plane, Polyline, Pos, Rectangle, Rot, Spline, Text, Vector, chamfer, extrude,
                       fillet, loft, make_face, mirror, sweep)
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from forma_mcp import picture  # noqa: E402

OUT = ROOT / "studio/apps/web/public/assets/tools"
SIZE = (172, 129)
PART, LIT, OTHER, GHOST = (150, 176, 204), (4, 217, 196), (224, 160, 32), (74, 84, 92)
UP = (Align.CENTER, Align.CENTER, Align.MIN)


def box(x=30, y=22, z=14, at=(0, 0, 0)):
    return Pos(*at) * Box(x, y, z, align=UP)


def post(r=6, h=16, at=(0, 0, 0)):
    return Pos(*at) * Cylinder(r, h, align=UP)


def arrow(at, way, long=11):
    """What the hand pulls."""
    plane = Plane(origin=at, z_dir=way)
    return plane * (Cylinder(0.7, long - 5, align=UP) + Pos(0, 0, long - 5) * Cone(2.2, 0, 5, align=UP)), LIT


def dot(at, r=1.8):
    return Pos(*at) * Box(2 * r, 2 * r, 2 * r), LIT


def rod(a, b, r=0.6, colour=LIT):
    a, b = Vector(*a), Vector(*b)
    return Plane(origin=a, z_dir=b - a) * Cylinder(r, (b - a).length, align=UP), colour


def patch(x, y, at):
    """A side that is picked."""
    return Pos(*at) * Box(x, y, 0.3, align=UP), LIT


def ring(shape, r=0.45):
    """The outline of a flat shape, as a thin bar."""
    return [(rod(tuple(edge @ (i / n)), tuple(edge @ ((i + 1) / n)), r)) for edge in shape.edges() for n in [1 if edge.geom_type.name == "LINE" else 14] for i in range(n)]


def edge_of(part):
    """The upper edge on the near side."""
    return part.edges().filter_by(Axis.X).sort_by(lambda one: (one.center().Z, -one.center().Y))[-1]


def frames():
    part = box()
    yield "add", [[], [(box(20, 16, 6, (0, 0, 18)), LIT)], [(box(20, 16, 12, (0, 0, 8)), LIT)], [(box(20, 16, 14), PART)]]
    flat = Rectangle(26, 18) - Pos(6, 0) * Circle(4)
    corner = [(-13, -9, 0), (13, -9, 0), (13, 9, 0), (-13, 9, 0)]
    yield "sketch", [[rod(corner[0], corner[1])], [rod(corner[i], corner[(i + 1) % 4]) for i in range(4)], ring(flat), [(extrude(flat, 12), PART)]]
    low, high = Rectangle(26, 20), Pos(0, 0, 20) * Circle(7)
    yield "loft", [ring(low), ring(low) + ring(high), [(loft([Rectangle(26, 20), Pos(0, 0, 10) * Rectangle(20, 17)]), PART)] + ring(high), [(loft([low, high]), PART)]]
    path = Spline((-15, 0, 0), (-5, 0, 12), (5, 0, 2), (15, 0, 14), tangents=((0.2, 0, 1), (0.4, 0, 1)))
    line = [rod(tuple(path @ (i / 24)), tuple(path @ ((i + 1) / 24)), 0.5) for i in range(24)]
    start = Plane(origin=path @ 0, z_dir=path % 0) * Circle(3)
    yield "sweep", [line[:12], line, line + ring(start), [(sweep(start, path=path), PART)]]
    letters = extrude(Pos(0, 0, 8) * Text("Ab", 13), 1.6)
    plate = box(32, 22, 8)
    yield "text", [[(plate, PART)], [(plate, PART), patch(32, 22, (0, 0, 8))], [(plate, PART), (extrude(Pos(-5, 0, 8) * Text("A", 13), 1.6), LIT)], [(plate, PART), (letters, OTHER)]]
    yield "pushpull", [[(box(z=8), PART)], [(box(z=8), PART), patch(30, 22, (0, 0, 8)), arrow((0, 0, 8), (0, 0, 1))], [(box(z=13), PART), patch(30, 22, (0, 0, 13)), arrow((0, 0, 13), (0, 0, 1))], [(box(z=19), PART)]]

    def cornered(up):
        base = box(28, 22, 10)
        return base if not up else base + loft([Pos(0, 0, 10) * Rectangle(28, 22), Pos(14 - 0.1, -11 + 0.1, 10 + up) * Rectangle(0.2, 0.2)])
    yield "reshape", [[(cornered(0), PART)], [(cornered(0), PART), dot((14, -11, 10)), arrow((14, -11, 11), (0, 0, 1))], [(cornered(6), PART), dot((14, -11, 16))], [(cornered(12), PART)]]
    near = edge_of(part)
    lit = rod(tuple(near @ 0), tuple(near @ 1), 0.9)
    yield "fillet", [[(part, PART)], [(part, PART), lit], [(fillet(near, 4), PART)], [(fillet(near, 9), PART)]]
    yield "chamfer", [[(part, PART)], [(part, PART), lit], [(chamfer(near, 4), PART)], [(chamfer(near, 9), PART)]]

    def hollow(deep, wall=3):
        return part - box(30 - 2 * wall, 22 - 2 * wall, deep + 1, (0, 0, 14 - deep))
    yield "shell", [[(part, PART)], [(part, PART), patch(30, 22, (0, 0, 14))], [(hollow(5), PART)], [(hollow(11), PART)]]

    def leaning(by):
        return box(28, 22, 18) if not by else loft([Rectangle(28, 22), Pos(0, 0, 18) * Rectangle(28 - by, 22 - by)])
    yield "draft", [[(leaning(0), PART)], [(leaning(0), PART), arrow((14, 0, 18), (-1, 0, 0), 10)], [(leaning(5), PART)], [(leaning(11), PART)]]
    yield "hole", [[(part, PART)], [(part, PART), dot((0, 0, 14), 1.4)], [(part, PART), (post(4.5, 14, (0, 0, 9)), LIT)], [(part - post(4.5, 30, (0, 0, -5)), PART)]]

    a, b = box(20, 18, 10, (-5, 0, 0)), post(8, 18, (8, 0, 0))
    yield "combine", [[(a, PART), (b, OTHER)], [(a, LIT), (b, OTHER)], [(a, LIT), (b, LIT)], [(a + b, PART)]]
    peg = post(5, 20, (0, 0, 0))
    yield "cut-out", [[(part, PART)], [(part, PART), (Pos(0, 0, 14) * peg, GHOST)], [(part, PART), (Pos(0, 0, 1) * peg, GHOST)], [(part - Pos(0, 0, -2) * peg, PART)]]
    c, d = box(20, 18, 14, (-6, 0, 0)), post(10, 14, (6, 0, 0))
    yield "overlap", [[(c, PART), (d, OTHER)], [(c, LIT), (d, OTHER)], [(c, LIT), (d, LIT)], [(c & d, PART)]]

    def halves(gap):
        return [(box(15, 22, 14, (-7.5 - gap, 0, 0)), PART), (box(15, 22, 14, (7.5 + gap, 0, 0)), PART)]
    saw = (Box(0.5, 30, 22, align=UP), LIT)
    yield "split", [[(part, PART)], [(part, PART), saw], halves(1.5), halves(5)]
    e, f = lambda x: box(12, 12, 12, (x - 9, 0, 0)), lambda x: post(6, 16, (x + 9, 0, 0))
    yield "group", [[(e(-4), PART), (f(-4), OTHER)], [(e(-4), LIT), (f(-4), LIT)], [(e(0), LIT), (f(0), LIT)], [(e(5), PART), (f(5), OTHER)]]
    yield "ungroup", [[(box(16, 16, 10) + post(5, 20), PART)], [(box(16, 16, 10) + post(5, 20), LIT)], [(box(16, 16, 10, (-6, 0, 0)), PART), (post(5, 20, (8, 0, 0)), OTHER)], [(box(16, 16, 10, (-9, 0, 0)), PART), (post(5, 20, (12, 0, 0)), OTHER)]]
    small = box(14, 12, 10)
    yield "move", [[(Pos(-10, 0, 0) * small, PART)], [(Pos(-10, 0, 0) * small, PART), arrow((-3, 0, 5), (1, 0, 0), 14)], [(Pos(8, 0, 0) * small, PART)], [(Pos(8, 0, 0) * Rot(0, 0, 40) * small, PART)]]

    def two(x):
        return [(box(26, 20, 6), PART), (post(5, 10, (x, x / 2, 6)), OTHER)]
    yield "align", [two(-8), [*two(-8), rod((0, -14, 6.4), (0, 14, 6.4), 0.4), rod((-17, 0, 6.4), (17, 0, 6.4), 0.4)], two(-4), two(0)]
    half = box(14, 18, 6, (-8, 0, 0)) + box(5, 18, 16, (-12, 0, 0))
    other = mirror(half, Plane.YZ)
    yield "mirror", [[(half, PART)], [(half, PART), (Box(0.5, 26, 22, align=UP), LIT)], [(half, PART), (other, LIT)], [(half, PART), (other, PART)]]
    row = [post(4, 10, (x, 0, 0)) for x in (-14, -4, 6, 16)]
    yield "pattern", [[(row[0], PART)], [(one, PART) for one in row[:2]], [(one, PART) for one in row[:3]], [(one, PART) for one in row]]
    yield "duplicate", [[(Pos(-9, 0, 0) * small, PART)], [(Pos(-9, 0, 0) * small, LIT)], [(Pos(-9, 0, 0) * small, PART), (Pos(0, 0, 6) * small, LIT)], [(Pos(-9, 0, 0) * small, PART), (Pos(9, 0, 0) * small, PART)]]
    floor = (Pos(0, 0, -0.6) * Box(36, 28, 0.5, align=UP), GHOST)
    yield "drop", [[floor, (Pos(0, 0, 16) * small, PART)], [floor, (Pos(0, 0, 16) * small, PART), arrow((0, -8, 15), (0, 0, -1))], [floor, (Pos(0, 0, 7) * small, PART)], [floor, (small, PART)]]
    wedge = extrude(Plane.XZ * make_face(Polyline((-10, 0), (10, 0), (-10, 16), close=True)), 8, both=True)
    slope = np.degrees(np.arctan2(16, 20))

    def tipped(part_of):
        turned = Rot(0, (180 - slope) * part_of, 0) * wedge
        return Pos(0, 0, -turned.bounding_box().min.Z) * turned
    top = max(wedge.faces(), key=lambda one: one.normal_at().Z)
    yield "lay-flat", [[floor, (wedge, PART)], [floor, (wedge, PART), (extrude(top, 0.3), LIT)], [floor, (tipped(0.5), PART)], [floor, (tipped(1), PART)]]

    def ruler(a, b, tick):
        ends = [rod(tuple(np.add(at, np.multiply(tick, -1.8))), tuple(np.add(at, np.multiply(tick, 1.8))), 0.45) for at in (a, b)]
        return [rod(a, b, 0.45), *ends]
    yield "measure", [[(part, PART)], [(part, PART), dot((-15, -11, 14), 1.2)], [(part, PART), dot((-15, -11, 14), 1.2), dot((15, -11, 14), 1.2)], [(part, PART), *ruler((-15, -15, 14), (15, -15, 14), (0, 1, 0))]]
    pot = post(13, 18) - post(9, 16, (0, 0, 3)) - post(3, 20, (0, 0, -1))

    def opened(y):
        return pot & Pos(0, y, 0) * Box(60, 60, 60, align=(Align.CENTER, Align.MIN, Align.CENTER))
    yield "section", [[(pot, PART)], [(pot, PART), (Pos(0, -13, 0) * Box(34, 0.4, 24, align=UP), LIT)], [(opened(-7), PART)], [(opened(0), PART)]]

    def stack(gap):
        return [(box(26, 20, 5), PART), (post(6, 7, (0, 0, 1 + 1.2 * gap)), OTHER), (box(26, 20, 4, (0, 0, 5 + 3 * gap)), PART)]
    yield "explode", [stack(0), stack(1.5), stack(3.5), stack(5)]
    slope, lean = extrude(Plane.XZ * make_face(Polyline((-15, 0), (15, 0), (15, 4), (-15, 15), (-15, 0))), 11, both=True), Plane(origin=(0, 0, 9.5), x_dir=(30, 0, -11), z_dir=(11, 0, 30))
    grid = [rod(tuple(lean.from_local_coords((x, -10, 0.3))), tuple(lean.from_local_coords((x, 10, 0.3))), 0.3) for x in (-13, -6.5, 0, 6.5, 13)] + [
        rod(tuple(lean.from_local_coords((-13, y, 0.3))), tuple(lean.from_local_coords((13, y, 0.3))), 0.3) for y in (-10, -5, 0, 5, 10)]
    yield "workplane", [[(slope, PART)], [(slope, PART), *grid], [(slope, PART), *grid, (lean * box(9, 9, 5), LIT)], [(slope, PART), (lean * box(9, 9, 9), OTHER)]]
    plate, peg, foot = box(30, 22, 5), post(3.5, 9, (6, 3, 5)), (-15, -11, 5)
    rule = [rod(foot, (15, -11, 5)), rod(foot, (-15, 11, 5))] + [rod((x, -11, 5), (x, -9, 5), 0.35) for x in range(-12, 15, 3)] + [rod((-15, y, 5), (-13, y, 5), 0.35) for y in range(-8, 11, 3)]
    yield "ruler", [[(plate, PART), (peg, OTHER)], [(plate, PART), (peg, OTHER), dot(foot)], [(plate, PART), (peg, OTHER), *rule], [(plate, PART), (peg, OTHER), *rule, rod((6, -11, 5.4), (6, 3, 5.4), 0.7), rod((-15, 3, 5.4), (6, 3, 5.4), 0.7)]]
    leaf = Pos(0, 0, 8) * make_face(Spline((-9, 0), (0, 6), (9, 0)) + Spline((9, 0), (0, -6), (-9, 0)))
    yield "svg", [ring(leaf), [(box(30, 22, 8), PART), *ring(leaf)], [(box(30, 22, 8), PART), (extrude(leaf, 0.4), LIT)], [(box(30, 22, 8) - extrude(leaf, -4), PART)]]
    wave = [rod((x, 5 * np.sin(x / 3), 14.3), (x + 1.5, 5 * np.sin((x + 1.5) / 3), 14.3), 0.7) for x in np.arange(-10, 10, 1.5)]
    yield "note", [[(part, PART)], [(part, PART), *wave[:5]], [(part, PART), *wave[:10]], [(part, PART), *wave]]


def strip(all_frames):
    """Four frames with one frame of view, so that only the tool's work moves."""
    meshes = [[(picture.mesh_of_shape(shape), colour) for shape, colour in frame] for frame in all_frames]
    ends = np.array([mesh.bounds for frame in meshes for mesh, _ in frame])
    bounds, out = (ends[:, 0].min(axis=0), ends[:, 1].max(axis=0)), Image.new("RGBA", (4 * SIZE[0], SIZE[1]))
    for n, frame in enumerate(meshes):
        if not frame:
            continue
        faces = np.cumsum([0, *(len(mesh.faces) for mesh, _ in frame)])
        whole = picture.Mesh(np.concatenate([mesh.points for mesh, _ in frame]), np.concatenate([mesh.normals for mesh, _ in frame]),
                             np.concatenate([mesh.face + faces[i] for i, (mesh, _) in enumerate(frame)]), [edge for mesh, _ in frame for edge in mesh.edges], [row for mesh, _ in frame for row in mesh.faces],
                             np.concatenate([np.full(len(mesh.points), i) for i, (mesh, _) in enumerate(frame)]))
        view = picture.draw(whole, (-56, 32), SIZE, margin=0.08, bounds=bounds, colours=[colour for _, colour in frame])
        big, s, (w, h) = view.image.astype(float), picture.SUPERSAMPLE, SIZE
        inked = (big != np.asarray(picture.BACKGROUND)).any(axis=2) | (view.triangle != -1)
        cover = inked.reshape(h, s, w, s).mean(axis=(1, 3))
        colour = (big * inked[:, :, None]).reshape(h, s, w, s, 3).sum(axis=(1, 3)) / np.maximum(1, inked.reshape(h, s, w, s).sum(axis=(1, 3)))[:, :, None]
        out.paste(Image.fromarray(np.dstack([colour, cover * 255]).clip(0, 255).astype(np.uint8), "RGBA"), (n * w, 0))
    return out


def main(wanted):
    names, drawn = set(re.findall(r'"?([\w-]+)"?: "', (ROOT / "studio/apps/web/src/ui/tips.ts").read_text().split("= {", 1)[1])), set()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, shown in frames():
        drawn.add(name)
        if not wanted or name in wanted:
            strip(shown).save(OUT / f"{name}.webp", quality=80, method=6)
    if names != drawn:
        print("not the same names as in ui/tips.ts:", sorted(names ^ drawn))
    return names != drawn


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
