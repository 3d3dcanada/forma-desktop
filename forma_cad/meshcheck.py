"""Mesh gates (WO-127).

`round_trip` is R5's `_round_trip` brought into GaryCAD. A mesh that trimesh reports watertight
in memory is not proof of anything: the STL that reaches the slicer is the file, written and
read back, and R5's rockified faces repeatedly came back broken from exactly that trip. So the
gate IS the trip.
"""
from __future__ import annotations

import os
import tempfile

import numpy as np


class MeshBroken(RuntimeError):
    """A mesh that did not survive being written and read back. Carries where."""


def round_trip(mesh, label: str = "the mesh", raise_on_broken: bool = True):
    """Write a binary STL, read it back, and report what broke. Returns the reloaded mesh —
    use THAT one, because it is the mesh the slicer will see."""
    import trimesh

    fd, path = tempfile.mkstemp(suffix=".stl", prefix="garycad-roundtrip-")
    os.close(fd)
    try:
        mesh.export(path)
        # A binary STL stores three loose vertices per triangle and shares nothing, so a mesh
        # loaded with process=False is never watertight and the check would be meaningless.
        # Merging is what every slicer does on load; the round trip has to do the same.
        back = trimesh.load(path, force="mesh", process=False)
        back.merge_vertices()
        back.remove_unreferenced_vertices()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

    broken = trimesh.repair.broken_faces(back)
    facts = {
        "label": label,
        "triangles": int(len(back.faces)),
        "watertight": bool(back.is_watertight),
        "broken_faces": int(len(broken)),
        "volume": float(back.volume),
    }
    if len(broken):
        pts = np.asarray(back.triangles, dtype=float)[np.asarray(broken, dtype=int)].reshape(-1, 3)
        facts["broken_bbox"] = [round(float(v), 2) for v in pts.min(axis=0)] + \
                               [round(float(v), 2) for v in pts.max(axis=0)]
        if raise_on_broken:
            raise MeshBroken(
                f"{label} did not survive the STL round trip: {len(broken)} broken faces "
                f"in bbox {facts['broken_bbox']}")
    return back, facts
