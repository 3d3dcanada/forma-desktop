"""A version of a project as the card draws it: one small binary with every body's triangles and lines.

A 4-byte little-endian length, that many bytes of JSON, then per body: corners (3 x uint16 over the
box), normals (3 x int8), triangles and line ends (uint32), all of it deflated. The corners are the
ones of CONTRACT.md's mesh, so the studio and the card show the same thing."""
from __future__ import annotations

import base64
import json
import os
import struct
import zlib

import numpy as np

from forma_cad import document as documents
from forma_cad.errors import InputError

from .. import link
from ..store import folder
from . import LARGEST


def packed(project: str, rev: int) -> str:
    """In base64, because the warm process answers in JSON."""
    if not os.path.isdir(folder(project)):
        raise InputError(f"there is no project {project!r}")
    document = documents.open_document(project)
    read = document.read(rev)
    made = [(body, entry, *_placed(document.mesh(entry["id"], entry["rev"]), body["transform"]))
            for body, entry in zip(read["doc"]["bodies"], read["bodies"])]
    if not made:
        raise InputError("there is nothing to look at yet")
    corners = np.concatenate([row[3] for row in made])
    low, high = corners.min(axis=0), corners.max(axis=0)
    step = max(float((high - low).max()), 1e-6) / 65535
    bodies, blocks = [], []
    for body, entry, header, points, normals, triangles, lines, ends in made:
        cells = [np.rint((p - low) / step).astype("<u2") for p in (points, lines)]
        parts = [cells[0], np.rint(normals * 127).astype("i1"), triangles.astype("<u4"), cells[1], ends.astype("<u4")]
        blocks += parts
        bodies.append({"name": body["name"], "color": body["color"], "visible": body["visible"],
                       "corners": len(points), "triangles": len(triangles), "linePoints": len(lines), "lines": len(ends),
                       "sizes": [{"name": d["name"], "label": d["label"], "value": d["value"]}
                                 for d in (entry.get("script") or {}).get("dimensions", [])]})
    head = json.dumps({"project": project, "rev": read["doc"]["rev"], "low": low.tolist(), "high": high.tolist(), "step": step,
                       "bodies": bodies}, separators=(",", ":")).encode()
    data = zlib.compress(b"".join([struct.pack("<I", len(head)), head, *(block.tobytes() for block in blocks)]), 6)
    if len(data) > LARGEST:
        raise InputError("this part has too many faces to turn in the conversation", hint="Open it in the studio.")
    return base64.b64encode(data).decode()


def _placed(data: bytes, transform: dict):
    """(header, corners, normals, triangles, line points, line ends) where the document has the body."""
    size = struct.unpack("<I", data[:4])[0]
    header, at = json.loads(data[4:4 + size]), 4 + size
    def take(count, kind):
        nonlocal at
        out = np.frombuffer(data, kind, count * 3, at).reshape(-1, 3)
        at += count * 12
        return out
    points, normals = take(header["vertices"], "<f4"), take(header["vertices"], "<f4")
    triangles, lines = take(header["triangles"], "<u4"), take(header["edgePoints"], "<f4")
    ends = [np.stack([np.arange(e["first"], e["first"] + e["count"] - 1), np.arange(e["first"] + 1, e["first"] + e["count"])], axis=1)
            for e in header["edges"] if e["count"] > 1]
    turn = np.array(documents.rotation(transform["rot"]))
    return (header, points @ turn.T + transform["pos"], normals @ turn.T, triangles, lines @ turn.T + transform["pos"],
            np.concatenate(ends) if ends else np.empty((0, 2), dtype=int))


def studio(project: str) -> str | None:
    """The address that opens this project in the studio, when it runs and works on the same files."""
    return link.address(project)
