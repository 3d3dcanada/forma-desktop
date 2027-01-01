"""Twelve ordinary parts, built through GaryCAD's MCP server the way an agent builds them, and checked.

    .venv/bin/python benchmarks/parts_suite.py [--runs 3] [--save] [--other build123d-mcp=/path/to/bin/build123d-mcp]

Each part is one or more `gary_run` steps, then one `gary_export` of STEP and STL. Nothing is taken from GaryCAD's own answers:
the files are opened here, with the CAD kernel and trimesh directly, and compared with a volume that is worked out below from
plain formulas, without the kernel. `--other` sends the same steps to another MCP server over the same client, and `--plain`
measures build123d alone, so that the times can be read next to something. `--save` writes benchmarks/RESULTS.md.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forma_mcp.stdio_client import StdioClient, payload_of, text_of  # noqa: E402

pi, tan, cos, acos, sqrt = math.pi, math.tan, math.cos, math.acos, math.sqrt


# ------------------------------------------------------------------------------ volumes by hand
def integral(function, low, high, steps=20000):
    width = (high - low) / steps
    return width * sum(function(low + (i + 0.5) * width) for i in range(steps))


def rounded(length, width, radius):
    return length * width - (4 - pi) * radius ** 2


def frustum(r1, r2, height):
    return pi * height / 3 * (r1 * r1 + r1 * r2 + r2 * r2)


def broken_edge(radius, size):
    """What a chamfer takes off the edge of a cylinder."""
    return pi * radius ** 2 * size - frustum(radius, radius - size, size)


def shoelace(points):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2


def rounded_polygon(points, radii):
    """A corner that turns by t loses r^2 (tan(t/2) - t/2) when it points out, and gains it when it points in."""
    area, n = shoelace(points), len(points)
    way = math.copysign(1, sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1])))
    for i, radius in radii.items():
        (ax, ay), (bx, by), (cx, cy) = points[i - 1], points[i], points[(i + 1) % n]
        cross, dot = (bx - ax) * (cy - by) - (by - ay) * (cx - bx), (bx - ax) * (cx - bx) + (by - ay) * (cy - by)
        turn = abs(math.atan2(cross, dot))
        area -= math.copysign(1, cross) * way * radius ** 2 * (tan(turn / 2) - turn / 2)
    return area


def lens(r1, r2, apart):
    """What two circles share."""
    a = acos((apart ** 2 + r1 ** 2 - r2 ** 2) / (2 * apart * r1))
    b = acos((apart ** 2 + r2 ** 2 - r1 ** 2) / (2 * apart * r2))
    return r1 ** 2 * (a - math.sin(2 * a) / 2) + r2 ** 2 * (b - math.sin(2 * b) / 2)


def hexagon(flats, inside=None):
    """A hexagon, or the part of it inside a circle."""
    apothem, corner = flats / 2, flats / sqrt(3)
    if inside is None or inside >= corner:
        return 2 * sqrt(3) * apothem ** 2
    if inside <= apothem:
        return pi * inside ** 2
    half = acos(apothem / inside)
    return 6 * (apothem ** 2 * tan(half) + inside ** 2 * (pi / 6 - half))


def hexagon_ends(flats, ends):
    """What the 15 degree chamfer takes off the corners, for each chamfered end."""
    corner, apothem = flats / sqrt(3), flats / 2
    high = (corner - apothem) * tan(math.radians(15))
    return ends * integral(lambda z: hexagon(flats) - hexagon(flats, corner - (corner - apothem) * z / high), 0, high)


def thread(diameter, pitch, clearance=0.0, inside=None):
    """An ISO thread for each mm of length: its profile, turned and averaged over one pitch."""
    ridge = 0.625 * sqrt(3) / 2 * pitch

    def area(z):
        up = 0 if z < 0.25 else (z - 0.25) / 0.3125 if z < 0.5625 else 1 if z < 0.6875 else (1 - z) / 0.3125
        radius = diameter / 2 - ridge + ridge * up + clearance
        return pi * (radius if inside is None else min(radius, inside)) ** 2
    return integral(area, 0, 1, 2000)


def involute_gear(teeth, module, root, tip, root_fillet):
    base, pitch, angle = teeth * module / 2 * cos(math.radians(20)), teeth * module / 2, math.radians(20)
    half = pi / (2 * teeth) + tan(angle) - angle        # of a tooth where the involute leaves the base circle

    def width(r):
        if r <= base:
            return 2 * half
        a = acos(base / r)
        return 2 * (half - (tan(a) - a))
    corners = 2 * teeth * (1 - pi / 4) * root_fillet ** 2
    return pi * root ** 2 + teeth * integral(lambda r: width(r) * r, root, tip) + corners


def snap_box():
    return (rounded(60, 40, 3) * 20 - rounded(56, 36, 1) * 18 - 2 * 11 * 3.5 * 2,
            rounded(60, 40, 3) * 2 + 2 * 10 * (1.6 * 12 + 1.2 * 3 / 2))


def hinge():
    barrel = 25 * pi
    joined = barrel + 30 * 3 - integral(lambda z: sqrt(25 - (z - 5) ** 2), 0, 3) - pi * 2.6 ** 2
    holes = 3 * pi * 2.1 ** 2 * 3
    return (joined * 24 + 24 * 3 * 16 - holes, joined * 15.2 + 24 * 3 * 24.8 - holes, pi * 2.5 ** 2 * 40 + pi * 16 * 2)


STAND = [(0, 0), (80, 0), (80, 6), (39, 6), (62, 88), (56, 90), (30, 6), (12, 6), (12, 16), (6, 16), (6, 6), (0, 6)]


def screw():
    head, tip = 5.54, 0.625 * sqrt(3) / 2 * 1.25        # the table has the highest head ISO 4017 allows, not the nominal 5.3
    cut = integral(lambda z: thread(8, 1.25) - thread(8, 1.25, inside=4 - z), 0, tip, 60)
    return hexagon(13) * head - hexagon_ends(13, 1) + thread(8, 1.25) * 30 - cut


# ------------------------------------------------------------------------------ the parts
PARTS = [
    ("Flange", ["part"], lambda: (pi * (50 ** 2 * 10 + 25 ** 2 * 20 - 15 ** 2 * 30 - 6 * 4.5 ** 2 * 10) - 2 * broken_edge(50, 1),), """
# plate with a hub
outer, hub, bore = 100, 50, 30  # mm
thick, high = 10, 30
UP = (Align.CENTER, Align.CENTER, Align.MIN)
plate = Cylinder(outer / 2, thick, align=UP)
plate = chamfer(plate.edges().filter_by(GeomType.CIRCLE), 1)
part = plate + Cylinder(hub / 2, high, align=UP)
###
# bore and bolt circle
bolt, circle, count = 9, 78, 6
part -= Cylinder(bore / 2, high, align=UP)
part -= [loc * Cylinder(bolt / 2, thick * 3) for loc in PolarLocations(circle / 2, count)]
"""),
    ("Enclosure with lid", ["box", "lid"], lambda: (
        rounded(80, 60, 6) * 30 - rounded(76, 56, 4) * 28 + 4 * pi * (3.5 ** 2 * 25 - 1.25 ** 2 * 12) - pi * 16 * 2,
        rounded(80, 60, 6) * 2 + (rounded(75.6, 55.6, 3.8) - rounded(71.6, 51.6, 1.8)) * 3 - 4 * pi * 1.7 ** 2 * 2), """
# shell
length, width, height, wall, corner = 80, 60, 30, 2, 6
box = extrude(RectangleRounded(length, width, corner), height)
box -= Pos(0, 0, wall) * extrude(RectangleRounded(length - 2 * wall, width - 2 * wall, corner - wall), height)
###
# screw posts and a cable hole
UP = (Align.CENTER, Align.CENTER, Align.MIN)
posts = GridLocations(length - 16, width - 16, 2, 2)
box += [Pos(0, 0, wall) * loc * Cylinder(3.5, 25, align=UP) for loc in posts]
box -= [Pos(0, 0, 15) * loc * Cylinder(1.25, 12, align=UP) for loc in posts]
box -= Pos(length / 2, 0, 15) * Rot(0, 90, 0) * Cylinder(4, 10)
###
# lid with a lip, beside the box
gap = 0.2
lip = RectangleRounded(length - 2 * wall - 2 * gap, width - 2 * wall - 2 * gap, corner - wall - gap)
lip -= RectangleRounded(length - 4 * wall - 2 * gap, width - 4 * wall - 2 * gap, corner - 2 * wall - gap)
lid = extrude(RectangleRounded(length, width, corner), wall) + Pos(0, 0, wall) * extrude(lip, 3)
lid -= [loc * Cylinder(1.7, 20) for loc in posts]
lid = Pos(0, width + 15, 0) * lid
"""),
    ("L bracket, gusset, countersinks", ["part"], lambda: (
        60 * 50 * 5 + 60 * 45 * 5 + 6 * 30 * 30 / 2 - 4 * (1 - pi / 4) * 64 * 5
        - 4 * (pi * 2.75 ** 2 * 5 + frustum(5.5, 2.75, 2.75) - pi * 2.75 ** 3),), """
# two plates
width, leg, thick = 60, 50, 5
base = Box(width, leg, thick, align=(Align.CENTER, Align.MIN, Align.MIN))
wall = Box(width, thick, leg, align=(Align.CENTER, Align.MIN, Align.MIN))
base = fillet(base.edges().filter_by(Axis.Z).group_by(Axis.Y)[-1], 8)
wall = fillet(wall.edges().filter_by(Axis.Y).group_by(Axis.Z)[-1], 8)
part = base + wall
###
# gusset
rib, reach = 6, 30
part += extrude(Plane.YZ * make_face(Polyline((thick, thick), (thick + reach, thick), (thick, thick + reach), close=True)), rib / 2, both=True)
###
# countersunk holes for M5
hole, head = 5.5, 11
sink = Cylinder(hole / 2, 3 * thick) + Cone(hole / 2, head / 2, (head - hole) / 2, align=(Align.CENTER, Align.CENTER, Align.MAX))
part -= [Pos(x, 35, thick) * sink for x in (-18, 18)]
part -= [Pos(x, thick, 35) * Rot(-90, 0, 0) * sink for x in (-18, 18)]
"""),
    ("20-tooth gear", ["part"], lambda: ((involute_gear(20, 2, 17.5, 22, 0.4) - pi * 16) * 10,), """
# involute gear, 20 degrees, module 2
import math
from domains.mechanisms.involute import spur_gear
teeth, module, thick, bore = 20, 2, 10, 8
part, _ = spur_gear(teeth, module, math.radians(20), 0, width=thick, ra=module * (teeth + 2) / 2, rf=module * (teeth - 2.5) / 2, bore=bore)
"""),
    ("M8 x 30 bolt", ["part"], lambda: (screw(),), """
# ISO 4017 screw with a real thread
from bd_warehouse.fastener import HexHeadScrew
from domains.mechanisms.threads import threaded
part = threaded(HexHeadScrew("M8-1.25", 30, fastener_type="iso4017"))
"""),
    ("M8 nut", ["part"], lambda: ((hexagon(13) - thread(8, 1.25, 0.1)) * 6.8 - hexagon_ends(13, 2),), """
# ISO 4032 nut with a real thread
from bd_warehouse.fastener import HexNut
from domains.mechanisms.threads import threaded
part = threaded(HexNut("M8-1.25"), clearance=0.1)
"""),
    ("Snap-fit box", ["box", "lid"], snap_box, """
# box with two windows
length, width, height, wall = 60, 40, 20, 2
box = extrude(RectangleRounded(length, width, 3), height)
box -= Pos(0, 0, wall) * extrude(RectangleRounded(length - 2 * wall, width - 2 * wall, 1), height)
window = Box(wall * 3, 11, 3.5)
box -= [Pos(x, 0, height - 10.5) * window for x in (-length / 2, length / 2)]
###
# lid with two hooks, upside down beside the box
hook, thick, catch, gap = 12, 1.6, 1.2, 0.2
lid = extrude(RectangleRounded(length, width, 3), wall)
side = length / 2 - wall - gap
profile = Plane.XZ * make_face(Polyline((side - thick, wall), (side, wall), (side, wall + hook - 3), (side + catch, wall + hook - 3),
                                       (side, wall + hook), (side - thick, wall + hook), close=True))
finger = extrude(profile, 5, both=True)
lid += [finger, Rot(0, 0, 180) * finger]
lid = Pos(0, width + 15, 0) * lid
"""),
    ("Hinge", ["leaf_a", "leaf_b", "pin"], hinge, """
# two leaves and a pin
long, wide, thick, barrel, bore = 40, 30, 3, 10, 5.2
def slab(y1, y2, start):
    return Pos(start, y1, 0) * Box(wide - start, y2 - y1, thick, align=(Align.MIN, Align.MIN, Align.MIN))
def knuckle(y1, y2):
    return Pos(0, y1, barrel / 2) * Rot(-90, 0, 0) * Cylinder(barrel / 2, y2 - y1, align=(Align.CENTER, Align.CENTER, Align.MIN)) + slab(y1, y2, 0)
through = Pos(0, long / 2, barrel / 2) * Rot(90, 0, 0) * Cylinder(bore / 2, 2 * long)
holes = [Pos(20, y, 0) * Cylinder(2.1, 20) for y in (8, 20, 32)]
###
leaf_a = slab(0, long, 6) + knuckle(0, 12) + knuckle(28, long)
leaf_a = leaf_a - through - holes
leaf_b = slab(0, long, 6) + knuckle(12.4, 27.6)
leaf_b = Rot(0, 0, 180) * (leaf_b - through - holes)
leaf_b = Pos(0, long, 0) * leaf_b
###
pin = Pos(0, 0, barrel / 2) * Rot(-90, 0, 0) * Cylinder(2.5, long, align=(Align.CENTER, Align.CENTER, Align.MIN))
pin += Pos(0, -2, barrel / 2) * Rot(-90, 0, 0) * Cylinder(4, 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
"""),
    ("Knob with M4 insert hole", ["part"], lambda: ((pi * 18 ** 2 - 12 * lens(18, 3, 19)) * 16 + pi * 49 * 6 - pi * 2.8 ** 2 * 9.1,), """
# grip with flutes
size, high, flutes = 36, 16, 12
UP = (Align.CENTER, Align.CENTER, Align.MIN)
part = Cylinder(size / 2, high, align=UP)
part -= [loc * Cylinder(3, high, align=UP) for loc in PolarLocations(size / 2 + 1, flutes)]
###
# foot, and the hole for an M4 heat-set insert 8.1 long
insert, deep = 5.6, 9.1
part += Pos(0, 0, -6) * Cylinder(7, 6, align=UP)
part -= Pos(0, 0, -6) * Cylinder(insert / 2, deep, align=UP)
"""),
    ("Phone stand", ["part"], lambda: (rounded_polygon(STAND, {0: 2, 1: 2, 4: 2, 5: 2, 8: 2, 3: 4, 6: 4}) * 70 - 14 * 6 * 20,), f"""
# side view, pulled out to its width
width = 70
points = {STAND}
side = Plane.XZ * make_face(Polyline(*points, close=True))
part = extrude(side, width / 2, both=True)
###
# soft corners
def corner(*numbers):
    lines = part.edges().filter_by(Axis.Y)
    return [lines.sort_by_distance((points[n][0], 0, points[n][1]))[0] for n in numbers]
part = fillet(corner(0, 1, 4, 5, 8), 2)
part = fillet(corner(3, 6), 4)
###
# room for the plug
plug = 14
part -= Pos(20, 0, 3) * Box(20, plug, 6)
"""),
    ("Hose adapter, 19 to 13 mm", ["part"], lambda: (
        3 * frustum(10.5, 9.2, 8) + pi * 13 ** 2 * 6 - 2 * broken_edge(13, 1) + 3 * frustum(7.4, 6.2, 6) - pi * 7 ** 2 * 26 - frustum(7, 4.5, 4) - pi * 4.5 ** 2 * 18,), """
# three barbs, a collar, three smaller barbs
line = [(0, 0)]
for n in range(3):
    line += [(9.2, 8 * n), (10.5, 8 * n + 8)]
line += [(12, 24), (13, 25), (13, 29), (12, 30)]
for n in range(3):
    line += [(7.4, 30 + 6 * n), (6.2, 36 + 6 * n)]
line += [(0, 48)]
part = revolve(Plane.XZ * make_face(Polyline(*line, close=True)), Axis.Z)
###
# one way through
big, small = 14, 9
hollow = make_face(Polyline((0, 0), (big / 2, 0), (big / 2, 26), (small / 2, 30), (small / 2, 48), (0, 48), close=True))
part -= revolve(Plane.XZ * hollow, Axis.Z)
"""),
    ("Plate with 30 holes", ["part"], lambda: (rounded(120, 90, 5) * 6 - 30 * pi * 2.5 ** 2 * 6,), """
# plate
length, width, thick = 120, 90, 6
part = extrude(RectangleRounded(length, width, 5), thick)
###
# 6 by 5 holes
hole, pitch_x, pitch_y = 5, 18, 16
part -= [loc * Cylinder(hole / 2, 3 * thick) for loc in GridLocations(pitch_x, pitch_y, 6, 5)]
"""),
]


# ------------------------------------------------------------------------------ building and checking
def steps(code: str) -> list[str]:
    return [step.strip() for step in code.split("###")]


def forma(folder: str, runs: int) -> list[dict]:
    rows = []
    with StdioClient(cwd=ROOT, env={"GARY_DATA_DIR": folder, "GARY_SERVICE_URL": "http://127.0.0.1:9", "GARY_MCP_PROFILE": "core"}) as client:
        def ask(tool, **arguments):
            begin = time.perf_counter()
            reply = payload_of(client.call("forma_" + tool, arguments))
            if not reply["ok"]:
                raise SystemExit(f"{arguments.get('project')}: {reply}")
            return reply, time.perf_counter() - begin
        ask("run", project="warm", code="part = Box(1, 1, 1)")
        for name, bodies, by_hand, code in PARTS:
            times, saved = [], []
            for number in range(runs):
                project = "".join(c if c.isalnum() else "_" for c in name.lower()) + f"_{number}"
                kept, total = set(), 0.0
                for step in steps(code):
                    kept |= {b for b in bodies if f"\n{b} = " in "\n" + step or f"\n{b}, " in "\n" + step}
                    reply, took = ask("run", project=project, code=step, **({"bodies": ",".join(b for b in bodies if b in kept)} if kept else {}))
                    total += took
                times.append(total)
                begin = time.perf_counter()
                files = [f["path"] for b in bodies for f in ask("export", project=project, formats="step,stl", body=b)[0]["files"]]
                saved.append(time.perf_counter() - begin)
            rows.append({"name": name, "bodies": bodies, "hand": by_hand(), "calls": len(steps(code)), "times": times, "export": saved,
                         "steps": [f for f in files if f.endswith(".step")], "stls": [f for f in files if f.endswith(".stl")]})
    return rows


def opened(row: dict) -> dict:
    """What the files hold, read with the kernel and trimesh."""
    from build123d import import_step
    import trimesh
    shapes = [import_step(path) for path in row["steps"]]
    meshes = [trimesh.load(path) for path in row["stls"]]
    volume = [s.volume for s in shapes]
    off = max(abs(v / h - 1) for v, h in zip(volume, row["hand"]))
    box = [s.bounding_box().size for s in shapes]
    row.update(solids=[len(s.solids()) for s in shapes], valid=all(s.is_valid for s in shapes), volume=volume, off=off,
               size=[[round(v, 2) for v in (b.X, b.Y, b.Z)] for b in box], watertight=all(m.is_watertight for m in meshes),
               mesh_off=max(abs(m.volume / v - 1) for m, v in zip(meshes, volume)), triangles=sum(len(m.faces) for m in meshes),
               faces=Counter(f.geom_type.name.lower() for s in shapes for f in s.faces()))
    row["good"] = row["valid"] and row["watertight"] and off <= 0.005 and row["solids"] == [1] * len(row["bodies"])
    return row


_PLAIN = """
import json, sys, time
from build123d import *
begin = time.perf_counter()
exec(compile(sys.stdin.read(), "part", "exec"), globals())
built = time.perf_counter()
for name in sys.argv[1].split(","):
    export_step(Part() + globals()[name], f"{sys.argv[2]}/{name}.step")
print(json.dumps([built - begin, time.perf_counter() - built]))
"""


def plain(folder: str, runs: int) -> dict[str, float]:
    """The same code in one Python, without GaryCAD: what the kernel itself needs."""
    out = {}
    for name, bodies, _, code in PARTS:
        times = []
        for _ in range(runs):
            done = subprocess.run([sys.executable, "-W", "ignore", "-c", _PLAIN, ",".join(bodies), folder], input=code.replace("###", ""), text=True,
                                  capture_output=True, cwd=ROOT)
            if done.returncode:
                raise SystemExit(done.stderr[-800:])
            times.append(json.loads(done.stdout.splitlines()[-1])[0])
        out[name] = statistics.median(times)
    return out


def another(command: str, runs: int) -> dict[str, float | str]:
    """The same steps sent to build123d-mcp: `execute` for each step, then the picture GaryCAD sends by itself."""
    out: dict[str, float | str] = {}
    env = {"PYTHONPATH": str(ROOT)}
    with StdioClient([command], cwd=tempfile.gettempdir(), env=env) as client:
        def ask(tool, **arguments):
            result = client.call(tool, arguments)
            return bool(result.get("isError")), text_of(result)
        ask("execute", code="from build123d import *\npart = Box(1, 1, 1)")
        for name, bodies, _, code in PARTS:
            times = []
            for _ in range(runs):
                ask("reset")
                begin = time.perf_counter()
                for number, step in enumerate(steps(code)):
                    failed, said = ask("execute", code=("from build123d import *\n" if not number else "") + step)
                    if failed or "Error" in said[:200]:
                        out[name] = " ".join(said.split())[:160]
                        break
                else:
                    show = "\n".join(f"show({b}, '{b}')" for b in bodies)
                    ask("execute", code=show)
                    ask("render_view")
                    times.append(time.perf_counter() - begin)
                    continue
                break
            if len(times) == runs:
                out[name] = statistics.median(times)
    return out


# ------------------------------------------------------------------------------ the table
def table(rows, alone, others) -> str:
    def seconds(value):
        return value if isinstance(value, str) else f"{value:.2f}"
    head = ["Part", "Calls", "GaryCAD, s", *(["build123d alone, s"] if alone else []), *[f"{n}, s" for n in others], "Size, mm", "Volume, mm³", "By hand, mm³", "Off",
            "Solids", "Valid STEP", "Closed STL", "Faces"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        lines.append("| " + " | ".join([
            r["name"], str(r["calls"]), f"{statistics.median(r['times']):.2f}", *([seconds(alone[r["name"]])] if alone else []),
            *[seconds(o.get(r["name"], "none")) if not isinstance(o.get(r["name"]), str) else "failed" for o in others.values()],
            "; ".join(" x ".join(f"{v:g}" for v in s) for s in r["size"]), "; ".join(f"{v:,.1f}" for v in r["volume"]),
            "; ".join(f"{v:,.1f}" for v in r["hand"]), f"{100 * r['off']:.3f} %", " + ".join(map(str, r["solids"])),
            "yes" if r["valid"] else "NO", "yes" if r["watertight"] else "NO",
            ", ".join(f"{n} {kind}" for kind, n in r["faces"].most_common())]) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--plain", action="store_true", help="also time build123d without GaryCAD")
    parser.add_argument("--other", metavar="NAME=COMMAND", action="append", default=[], help="also time build123d-mcp")
    parser.add_argument("--save", action="store_true", help="write benchmarks/RESULTS.md")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        rows = [opened(row) for row in forma(os.path.realpath(folder), options.runs)]
        alone = plain(folder, options.runs) if options.plain else {}
    others = {name: another(command, options.runs) for name, _, command in (o.partition("=") for o in options.other)}
    text = table(rows, alone, others)
    print(text)
    for name, found in others.items():
        for part, said in found.items():
            if isinstance(said, str):
                print(f"{name}, {part}: {said}")
    good = sum(r["good"] for r in rows)
    print(f"{good} of {len(rows)} right; exports took {sum(statistics.median(r['export']) for r in rows):.1f} s in all; "
          f"STL volume at most {100 * max(r['mesh_off'] for r in rows):.2f} % from the exact part")
    if options.save:
        save(text, rows, good, options, alone, others)
    raise SystemExit(0 if good == len(rows) else 1)


def save(text, rows, good, options, alone, others):
    import importlib.metadata as versions
    path = ROOT / "benchmarks" / "RESULTS.md"
    notes = path.read_text().partition("\n## Notes\n")[2] if path.exists() else ""
    path.write_text(f"""# Twelve parts, built and checked

Written by `benchmarks/parts_suite.py` on {date.today()}: {platform.system()} {platform.machine()}, {os.cpu_count()} CPUs, Python {platform.python_version()},
build123d {versions.version('build123d')}. {good} of {len(rows)} parts are right: one valid solid for each body, volume within 0.5 % of a calculation by hand, closed STL.

Times are the median of {options.runs} runs, from sending the first call to the last answer, on a server that is already warm.

{text}

## Notes
{notes}""")


if __name__ == "__main__":
    main()
