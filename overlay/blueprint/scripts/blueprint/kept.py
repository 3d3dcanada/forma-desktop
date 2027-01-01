"""Views kept in a folder, so that a sheet drawn again, under another title or on other paper, needs no second look at the part.

The folder belongs to one shape: whoever names it gives another shape another folder. A view that cannot be read is made again.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable

from build123d import Compound, Edge

from forma_cad.worker import read_brep, write_brep

from . import section
from .projection import ProjectedView, project_view


def view(folder: str | None, model, name: str) -> ProjectedView:
    return _kept(folder, name, lambda: (project_view(model, name), []))[0]


def cut(folder: str | None, model, axis: str, at: float):
    return _kept(folder, f"section-{axis}-{at!r}", lambda: section.cut(model, axis, at))


def _kept(folder: str | None, name: str, make: Callable):
    if not folder:
        return make()
    path = os.path.join(folder, f"{name}.view")
    try:
        with open(path, "rb") as f:
            return _unpacked(f.read())
    except Exception:       # not there, or cut short
        pass
    made = make()
    os.makedirs(folder, exist_ok=True)
    waiting = f"{path}.{os.getpid()}.{threading.get_ident()}"
    with open(waiting, "wb") as f:
        f.write(_packed(*made))
    os.replace(waiting, path)
    return made


def _packed(view: ProjectedView, faces: list) -> bytes:
    kinds = view.visible, view.smooth, view.hidden
    head = {"name": view.name, "bbox": view.bbox_2d, "kinds": [len(edges) for edges in kinds],
            "faces": [[[tuple(point) for point in ring] for ring in rings] for rings in faces]}
    return json.dumps(head).encode() + b"\n" + write_brep(Compound([edge for edges in kinds for edge in edges]).wrapped)


def _unpacked(data: bytes):
    head, _, shape = data.partition(b"\n")
    head = json.loads(head)
    edges = [Edge(child.wrapped) for child in Compound(read_brep(shape))]
    if len(edges) != sum(head["kinds"]):
        raise ValueError("lines are missing")
    kinds = []
    for many in head["kinds"]:
        kinds.append(edges[:many])
        edges = edges[many:]
    return ProjectedView(head["name"], *kinds, tuple(head["bbox"])), [[[tuple(point) for point in ring] for ring in rings] for rings in head["faces"]]
