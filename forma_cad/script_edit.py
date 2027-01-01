"""Where a drawn text goes, in the words of a script: for an agent whose own code takes one more line (forma_mcp/codeline.py)."""
from __future__ import annotations

import math

from . import geometry
from .errors import InputError


def on_flat_face(shape, place: dict, what: str):
    """(its number, the face, the point, the way its X points) of a step that stands at `pos` with +Z out of a flat face."""
    from build123d import Edge, Face, Vector

    from .ops import transform_shape
    if place.get("scale") or place.get("mirror"):
        raise InputError(f"{what} in a script takes pos and rot only", hint="Give its own sizes instead of a scale.")
    out, along = (Edge(transform_shape(Edge.make_line((0, 0, 0), way).wrapped, translate=place.get("pos"), rotate=place.get("rot")))
                  for way in ((0, 0, 1), (1, 0, 0)))
    at = out @ 0
    for info in geometry.enumerate_faces(shape):
        if info.surface_type != "plane" or info.normal is None or (out % 0).dot(Vector(*info.normal)) < 1 - 1e-6:
            continue
        face = Face(info.face)
        if face.distance_to(at) <= 0.01:
            return info.ordinal, face, at, along % 0
    raise InputError(f"there is no flat face there for {what} to go {'in' if what == 'a hole' else 'on'}",
                     hint="Give transform.pos on a flat face, and transform.rot so that +Z points out of it.")


def text_place(shape, step) -> tuple:
    """(the number of the face, the face, how far right and up of its middle, the turn) for `forma_cad.text.text_on`."""
    from .text import way_of
    number, face, at, along = on_flat_face(shape, step["transform"], "a text")
    plane = way_of(face)
    off = at - plane.origin
    turn = math.degrees(math.atan2(along.dot(plane.y_dir), along.dot(plane.x_dir)))
    return number, face, (off.dot(plane.x_dir), off.dot(plane.y_dir)), 0 if abs(turn) < 1e-6 else turn


def text_options(params: dict, mode: str, turn: float) -> str:
    """What the line says beside the words and the sizes: only what is not the usual."""
    out = ["raised=True"] if mode == "add" else []
    out += [f'{key}="{params[key]}"' for key, usual in (("font", "plain"), ("align", "center")) if params.get(key) not in (None, usual)]
    return "".join(f", {one}" for one in out + ([f"turn={_text(turn)}"] if turn else []))


def _text(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text
