"""A section: the part cut through at a place along X, Y or Z, seen from the side that was taken away."""
from __future__ import annotations

import re

from build123d import Compound, Vector
from build123d.topology import Shape
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.gp import gp_Pnt
from OCP.TopAbs import TopAbs_IN

from forma_cad import ops

from .projection import corners, edge_points, project_view

# Along X one looks from the right, along Y from the front and along Z from the top, as in the views of those names.
_FROM = {"x": ("right", 0, 1), "y": ("front", 1, -1), "z": ("top", 2, 1)}


def parse(text: str) -> tuple[str, float]:
    axis, _, at = text.replace(" ", "").lower().partition("=")
    if axis not in _FROM or not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", at):
        raise ValueError(f"A section is given as x=, y= or z= and a place in mm, such as z=10, not {text!r}")
    return axis, float(at)


def cut(model: Shape, axis: str, at: float):
    """(the view, the cut faces as lists of rings in the view, the outer ring first)."""
    name, along, sign = _FROM[axis]
    ends = corners(model)
    low, high = (tuple(end)[along] for end in ends)
    if not low < at < high:
        raise ValueError(f"The section {axis}={at:g} misses the part: it goes from {low:.6g} to {high:.6g}")
    way = [float(i == along) for i in range(3)]
    halves = [ops.split_by_plane(solid.wrapped, [at * w for w in way], way)[1 if sign > 0 else 0] for solid in model.solids()]
    half = Compound(children=[solid for rest in halves if rest for solid in Shape(rest).solids()])
    faces = [face for face in half.faces() if face.is_planar and abs(tuple(face.normal_at())[along]) > 1 - 1e-9
             and abs(tuple(face.center())[along] - at) < 2e-3]
    view = project_view(half, name)
    centre = sum(corners(half), Vector()) / 2

    def flat(point: Vector) -> tuple[float, float]:
        x, y, z = tuple(point - centre)
        return {"x": (y, z), "y": (x, z), "z": (x, y)}[axis]

    def covered(edge) -> bool:
        """Nothing is in front of a cut face, so a line in one is a line behind it, which the kernel at times calls visible."""
        for point in edge_points(edge, 4)[1:-1] or [tuple((edge @ 0.5))[:2]]:
            place = [value + middle for value, middle in zip(point, flat(centre * 2))]
            place.insert(along, at)
            if not any(BRepClass_FaceClassifier(face.wrapped, gp_Pnt(*place), 2e-3).State() == TopAbs_IN for face in faces):
                return False
        return True
    view.visible, view.smooth = ([edge for edge in edges if not covered(edge)] for edges in (view.visible, view.smooth))
    return view, [[[flat(point) for point in _ring(wire)] for wire in (face.outer_wire(), *face.inner_wires()) if wire.edges()] for face in faces]


def _ring(wire) -> list[Vector]:
    points = []
    for edge in wire.order_edges():
        count = 1 if edge.geom_type.name == "LINE" else 48
        points += [edge.position_at(i / count) for i in range(count)]
    return points
