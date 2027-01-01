"""Ids written on a picture, two parts side by side, and what changed between them.

Labels are the ids an edit takes: f7 is the seventh face of the kernel, e12 the twelfth edge.
"""
from __future__ import annotations

import numpy as np

from .picture import (ADDED, BACKGROUND, BODY, DIM, INK, REMOVED, SUPERSAMPLE, View, draw, finished, font, number)

FACE_INK, EDGE_INK, HOLE_INK = (9, 76, 156), (145, 60, 0), (128, 0, 96)


def _room(mask: np.ndarray) -> tuple[int, int, float]:
    """The spot in a region farthest from its border: (x, y, distance), so a label sits inside it."""
    from scipy.ndimage import distance_transform_edt
    rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    top, left = rows[0], columns[0]
    part = np.pad(mask[top:rows[-1] + 1, left:columns[-1] + 1], 1)
    distance = distance_transform_edt(part)
    y, x = np.unravel_index(int(distance.argmax()), distance.shape)
    return left + x - 1, top + y - 1, float(distance[y, x])


def face_spots(view: View, mesh) -> dict[int, tuple[float, float, float]]:
    """Visible faces: number -> (x, y, room) in picture pixels."""
    seen = np.where(view.triangle >= 0, mesh.face[np.clip(view.triangle, 0, None)], 0)
    spots = {}
    for face in np.unique(seen[seen > 0]):
        mask = seen == face
        if mask.sum() >= 12 * SUPERSAMPLE ** 2:
            x, y, room = _room(mask)
            spots[int(face)] = (x / SUPERSAMPLE, y / SUPERSAMPLE, room / SUPERSAMPLE)
    return spots


def edge_spots(view: View, mesh) -> dict[int, tuple[float, float, float]]:
    """Visible edges: number -> a point near the middle of the part that shows."""
    from scipy.ndimage import maximum_filter
    height, width = view.triangle.shape
    # The nearest thing within a picture pixel: an edge right behind another one is not visible.
    front = maximum_filter(view.depth, size=2 * SUPERSAMPLE + 1)
    slack = 8 / view.scale
    spots = {}
    for ordinal, line in mesh.edges:
        flat = view.project(_dense(line))
        if np.ptp(flat[:, 0]) + np.ptp(flat[:, 1]) < 6:
            continue                    # seen end on
        x, y = (flat[:, 0] * SUPERSAMPLE).astype(int), (flat[:, 1] * SUPERSAMPLE).astype(int)
        inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
        shown = inside.copy()
        shown[inside] = flat[inside, 2] >= front[y[inside], x[inside]] - slack
        if shown.sum() < 5:
            continue
        good = np.flatnonzero(shown)
        middle = good[len(good) // 2]
        spots[int(ordinal)] = (float(flat[middle, 0]), float(flat[middle, 1]), 0.0)
    return spots


def _dense(line: np.ndarray) -> np.ndarray:
    if len(line) > 12:
        return line
    t = np.linspace(0, len(line) - 1, 41)
    low = np.minimum(t.astype(int), len(line) - 2)
    return line[low] + (line[low + 1] - line[low]) * (t - low)[:, None]


def write_labels(image, wanted: list[tuple[str, tuple, tuple]]) -> list[str]:
    """Write each (text, spot, colour) without covering another one. A label that does not fit in
    its own face stands beside it with a line. Returns the texts there was room for."""
    from PIL import ImageDraw
    pen, text, taken, done = ImageDraw.Draw(image), font(12), [], []
    width, height = image.size
    for label, (x, y, room), ink in sorted(wanted, key=lambda w: -w[1][2]):
        left, top, right, bottom = pen.textbbox((0, 0), label, font=text)
        w, h = right - left + 6, bottom - top + 5
        tries = [(x, y)] + [(x + r * np.cos(a), y + r * np.sin(a)) for r in (18, 28, 40, 56, 76)
                            for a in np.arange(12) * np.pi / 6 - np.pi / 4]
        for i, (cx, cy) in enumerate(tries):
            if i == 0 and room < h * 0.55:
                continue
            box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
            if box[0] < 1 or box[1] < 1 or box[2] > width - 1 or box[3] > height - 1:
                continue
            if any(box[0] < t[2] + 1 and box[2] > t[0] - 1 and box[1] < t[3] + 1 and box[3] > t[1] - 1 for t in taken):
                continue
            if i:
                pen.line([(x, y), (cx, cy)], fill=ink)
                pen.ellipse([x - 2, y - 2, x + 2, y + 2], fill=ink)
            pen.rounded_rectangle(box, 3, fill=(255, 255, 255), outline=ink)
            pen.text((cx, cy), label, fill=ink, font=text, anchor="mm")
            taken.append(box)
            done.append(label)
            break
    return done


# ------------------------------------------------------------------------------ before and after
def changed_faces(old, new) -> tuple[list[int], list[int]]:
    """Faces of `old` that are gone and faces of `new` that are not in `old`, by what they look like."""
    def looks(mesh):
        return {f["ordinal"]: (f["surfaceType"], round(f["area"], 2), *(round(c, 2) + 0.0 for c in f["center"])) for f in mesh.faces}
    before, after = looks(old), looks(new)
    return ([n for n, look in before.items() if look not in set(after.values())],
            [n for n, look in after.items() if look not in set(before.values())])


def side_by_side(old, new, titles=("before", "after"), *, camera="iso", size=(900, 430)):
    """Both parts from the same side at the same scale: what went away in red, what is new in green."""
    from PIL import Image, ImageDraw
    gone, came = changed_faces(old, new)
    low = np.minimum(old.bounds[0], new.bounds[0])
    high = np.maximum(old.bounds[1], new.bounds[1])
    page = Image.new("RGB", size, BACKGROUND)
    pen, half = ImageDraw.Draw(page), size[0] // 2
    for i, (mesh, faces, colour, title) in enumerate(((old, gone, REMOVED, titles[0]), (new, came, ADDED, titles[1]))):
        tint = tuple(int(c * 0.75 + b * 0.25) for c, b in zip(colour, BODY))
        view = draw(mesh, camera, (half, size[1] - 26), bounds=(low, high), face_colours=dict.fromkeys(faces, tint))
        page.paste(finished(view), (i * half, 26))
        pen.text((i * half + 8, 5), f"{title}   {' x '.join(number(v) for v in mesh.bounds[1] - mesh.bounds[0])} mm", fill=INK, font=font(14))
    pen.line([(half, 0), (half, size[1])], fill=(210, 214, 220))
    pen.text((half - 8, 6), f"red: {len(gone)} faces gone or changed", fill=DIM, font=font(12), anchor="ra")
    pen.text((size[0] - 8, 6), f"green: {len(came)} new or changed", fill=DIM, font=font(12), anchor="ra")
    return page, gone, came
