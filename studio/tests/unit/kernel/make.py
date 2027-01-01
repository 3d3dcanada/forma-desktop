"""Writes distances.json: a part with every kind of face, and the distance the CAD kernel measures between each two of
its faces and edges. From the repo: .venv/bin/python studio/tests/unit/kernel/make.py"""

import base64
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[4]))

from build123d import Axis, Box, Cone, Cylinder, Pos, Rot, Sphere, Torus, fillet
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from forma_cad import bodies, geometry


def part():
    plate = Box(60, 40, 10)
    plate = fillet(plate.edges().filter_by(Axis.Z).sort_by(Axis.X)[-2:], 6)
    plate -= Pos(-15, 5, 0) * Cylinder(4, 10)
    plate -= Pos(10, -5, 0) * Cylinder(3, 10) + Pos(10, -5, 3.5) * Cone(3, 6, 3)
    wedge = Pos(-20, -8, 9) * Rot(0, 25, 10) * Box(14, 10, 12)
    ball = Pos(18, 8, 11) * Sphere(5)
    ring = Pos(-4, 0, 20) * Rot(70, 15, 0) * Torus(7, 1.5)
    post = Pos(24, -14, 9) * Rot(0, -20, 0) * Cylinder(2.5, 14)
    return plate + wedge + ball + post, ring


def main():
    out, solids = {"parts": []}, []
    for shape in part():
        entry = bodies.describe(shape.wrapped)
        data = bodies.mesh(shape.wrapped, (0.15, 0.35))
        out["parts"].append({"faces": entry["faces"], "edges": entry["edges"], "mesh": base64.b64encode(data).decode()})
        solids.append(shape.wrapped)
    named = [(at, one["id"], shape) for at, solid in enumerate(solids) for one, shape in found(out["parts"][at], solid)]
    out["pairs"] = []
    for i, (body, name, shape) in enumerate(named):
        for other, second, against in named[i + 1:]:
            far = BRepExtrema_DistShapeShape(shape, against)
            out["pairs"].append([body, name, other, second, round(far.Value(), 7)])
    pathlib.Path(__file__).with_name("distances.json").write_text(json.dumps(out, separators=(",", ":")))
    print(len(named), "faces and edges,", len(out["pairs"]), "pairs")


def found(part, solid):
    faces = {info.ordinal: info.face for info in geometry.enumerate_faces(solid)}
    edges = {info.ordinal: info.edge for info in geometry.enumerate_edges(solid)}
    return [(one, faces[one["ordinal"]]) for one in part["faces"]] + [(one, edges[one["ordinal"]]) for one in part["edges"]]


main()
