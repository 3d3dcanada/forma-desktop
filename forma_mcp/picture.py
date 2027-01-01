"""Draw a part straight from the kernel's own mesh: no browser, no graphics card, no display.

A picture used to need a new Python and a new Chrome, 5 to 20 seconds each. This draws a sheet
of four views in a few tenths of a second with numpy, inside the warm process that already holds
the kernel. Because every pixel remembers which face it came from, labels, colours and cuts use
the kernel's own face and edge numbers, the same ones an edit takes.

Millimetres in, Z up. Views are parallel projections, so what looks equal is equal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np

BACKGROUND = (255, 255, 255)
BODY = (196, 203, 212)
CUT = (232, 150, 72)
ADDED = (46, 160, 67)
REMOVED = (207, 34, 46)
INK = (28, 32, 38)
DIM = (70, 78, 90)
SUPERSAMPLE = 2
SCAN_MAX = 100_000             # triangles of a scanned shape that are drawn

# View direction: azimuth is measured from +X towards +Y, elevation from the ground plane, and
# names say where the viewer stands. "front" looks along +Y, as in the studio and the drawings.
CAMERAS = {"front": (-90, 0), "back": (90, 0), "right": (0, 0), "left": (180, 0),
           "top": (-90, 90), "bottom": (-90, -90), "iso": (-45, 35.264)}
DISPLAYS = ("solid", "hidden_edges", "rendered", "transparent", "wireframe")


# ------------------------------------------------------------------------------ geometry in
@dataclass
class Mesh:
    """Triangles with the face each came from, and edges as polylines with their number."""
    points: np.ndarray                      # (T, 3, 3) mm
    normals: np.ndarray                     # (T, 3, 3)
    face: np.ndarray                        # (T,) 1-based face number
    edges: list = field(default_factory=list)        # [(edge number, (N, 3) points)]
    faces: list = field(default_factory=list)        # kernel face facts, in number order
    body: np.ndarray | None = None          # (T,) index into colours, when there are several bodies

    @property
    def bounds(self):
        flat = self.points.reshape(-1, 3)
        return flat.min(axis=0), flat.max(axis=0)


def _of_net(shape) -> Mesh:
    """A scanned shape: its flat sides are its faces."""
    from forma_cad import net
    faces, seen = net.describe(shape)["faces"], net.lighter(shape, SCAN_MAX)
    points = seen.points[seen.triangles]
    across = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    normals = across / np.maximum(np.linalg.norm(across, axis=1), 1e-30)[:, None]
    return Mesh(points, np.repeat(normals[:, None], 3, axis=1), net._on_flats(seen.points, seen.triangles, faces, seen.longest) + 1, [], faces)


def mesh_of_shape(shape, tolerance: float | None = None) -> Mesh:
    from forma_cad.net import Net
    if isinstance(shape, Net):
        return _of_net(shape)
    from forma_cad import geometry
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    raw = getattr(shape, "wrapped", shape)
    angle = 0.25
    if tolerance is None:
        low, high = geometry.bbox(raw)
        tolerance = max(0.01, math.dist(low, high) * 0.001)
        if any("bspline" in face.surface_type.lower() for face in geometry.enumerate_faces(raw)):
            tolerance, angle = 2 * tolerance, 0.5       # a thread takes seven seconds at the finer setting, and looks the same
    corners, normals, face, rows = _triangles(raw, tolerance, angle)
    edges = []
    for info in geometry.enumerate_edges(raw):
        try:
            curve = BRepAdaptor_Curve(info.edge)
            start, stop = curve.FirstParameter(), curve.LastParameter()
            steps = 1 if info.curve_type == "line" else min(2000, max(12, int(info.length / (tolerance * 12))))
            points = [curve.Value(start + (stop - start) * i / steps) for i in range(steps + 1)]
        except Exception:  # noqa: BLE001 - a seam or a degenerate edge has no curve to draw
            continue
        edges.append((info.ordinal, np.array([[p.X(), p.Y(), p.Z()] for p in points])))
    return Mesh(corners, normals, face, edges, rows)


def _triangles(raw, tolerance: float, angle: float):
    """(corners, their normals, the face number of each triangle, a row for each face), as arrays."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from forma_cad import geometry
    BRepMesh_IncrementalMesh(raw, tolerance, False, angle, True)
    points, normals, numbers, rows, first = [], [], [], [], 0
    for info in geometry.enumerate_faces(raw):
        place = TopLoc_Location()
        net, count = BRep_Tool.Triangulation_s(info.face, place), 0
        if net is not None:
            if not net.HasNormals():
                BRepLib_ToolTriangulatedShape.ComputeNormals_s(info.face, net)
            size, count = net.NbNodes(), net.NbTriangles()
            corners = np.array([net.Node(i).Coord() for i in range(1, size + 1)], dtype=float)
            away = np.array([net.Normal(i).Coord() for i in range(1, size + 1)], dtype=float)
            index = np.array([net.Triangle(i).Get() for i in range(1, count + 1)], dtype=np.int64) - 1
            if not place.IsIdentity():
                move = place.Transformation()
                matrix = np.array([[move.Value(r, c) for c in range(1, 5)] for r in range(1, 4)])
                corners, away = corners @ matrix[:, :3].T + matrix[:, 3], away @ matrix[:, :3].T
            if info.face.Orientation() == TopAbs_REVERSED:
                index = index[:, [0, 2, 1]]
            corners, away = corners[index], away[index]
            across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
            if np.einsum("ij,ij->", across, away[:, 0]) < 0:        # they follow the surface, not the side that is outside
                away = -away
            points.append(corners)
            normals.append(away)
            numbers.append(np.full(count, info.ordinal, dtype=np.int32))
        rows.append({"ordinal": info.ordinal, "id": f"f{info.ordinal}", "surfaceType": info.surface_type, "area": info.area,
                     "center": list(info.center), "normal": list(info.normal) if info.normal is not None else None,
                     "triangleStart": first, "triangleCount": count})
        first += count
    if not points:
        return np.empty((0, 3, 3)), np.empty((0, 3, 3)), np.empty(0, dtype=np.int32), rows
    return np.concatenate(points), np.concatenate(normals), np.concatenate(numbers), rows


def mesh_of_file(path: str) -> Mesh:
    if path.lower().endswith((".step", ".stp")):
        from forma_cad.geometry import load_shape
        return mesh_of_shape(load_shape(path))
    from forma_cad.lint import load_any
    mesh = load_any(path)[1].copy()
    mesh.merge_vertices()
    normals = np.repeat(np.asarray(mesh.face_normals)[:, None, :], 3, axis=1)
    sharp = mesh.face_adjacency_angles > math.radians(30)
    edges = [(0, np.asarray(mesh.vertices[pair])) for pair in mesh.face_adjacency_edges[sharp]]
    return Mesh(np.asarray(mesh.triangles, dtype=float), normals.astype(float),
                np.ones(len(mesh.faces), dtype=np.int32), edges)


def joined(meshes: list[Mesh]) -> Mesh:
    """Several bodies in one picture. Face numbers stay per body; `body` tells them apart."""
    return Mesh(np.concatenate([m.points for m in meshes]), np.concatenate([m.normals for m in meshes]),
                np.concatenate([m.face for m in meshes]), [e for m in meshes for e in m.edges],
                [f for m in meshes for f in m.faces],
                np.concatenate([np.full(len(m.face), i, dtype=np.int32) for i, m in enumerate(meshes)]))


# ------------------------------------------------------------------------------ one view
def camera_axes(camera) -> np.ndarray:
    """Rows: right, up, towards the viewer."""
    if isinstance(camera, str) and camera not in CAMERAS:
        try:
            azimuth, elevation = (float(v) for v in camera.split(":"))
        except ValueError:
            raise ValueError(f"unknown view {camera!r}: use {', '.join(CAMERAS)} or \"azimuth:elevation\" in degrees") from None
    else:
        azimuth, elevation = CAMERAS[camera] if isinstance(camera, str) else camera
    a, e = math.radians(azimuth), math.radians(elevation)
    out = np.array([math.cos(e) * math.cos(a), math.cos(e) * math.sin(a), math.sin(e)])
    right = np.array([-math.sin(a), math.cos(a), 0.0])
    return np.array([right, np.cross(out, right), out])


@dataclass
class View:
    """A drawn view and how to get from millimetres to its pixels."""
    image: np.ndarray           # (H, W, 3) uint8
    triangle: np.ndarray        # (h, w) index of the triangle seen at each supersampled pixel, -1 none
    depth: np.ndarray
    axes: np.ndarray
    scale: float                # pixels per mm, before supersampling
    centre: np.ndarray          # mm along right and up at the image centre
    size: tuple

    def project(self, points) -> np.ndarray:
        """(N, 3) mm to (N, 3): pixel x, pixel y, depth in mm."""
        flat = np.asarray(points, dtype=float).reshape(-1, 3) @ self.axes.T
        width, height = self.size
        return np.column_stack([(flat[:, 0] - self.centre[0]) * self.scale + width / 2,
                                height / 2 - (flat[:, 1] - self.centre[1]) * self.scale, flat[:, 2]])


def _spans(tri: np.ndarray, width: int, height: int, keep=None):
    """Every pixel covered by every triangle: (triangle index, flat pixel index, depth, u, v).
    Rows first, then pixels in each row, all with numpy, so many triangles cost no Python loop."""
    y = tri[:, :, 1]
    first = np.clip(np.ceil(y.min(axis=1) - 0.5), 0, height).astype(np.int64)
    last = np.clip(np.floor(y.max(axis=1) - 0.5), -1, height - 1).astype(np.int64)
    rows = np.maximum(0, last - first + 1)
    index = np.repeat(np.arange(len(tri)), rows)
    if not len(index):
        return None
    offset = np.arange(len(index)) - np.repeat(np.cumsum(rows) - rows, rows)
    row = first[index] + offset
    centre = row + 0.5
    left, right = np.full(len(index), np.inf), np.full(len(index), -np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        ax, ay, bx, by = tri[index, i, 0], tri[index, i, 1], tri[index, j, 0], tri[index, j, 1]
        low, high = np.minimum(ay, by), np.maximum(ay, by)
        hit = (centre >= low) & (centre <= high) & (high > low)
        x = ax[hit] + (centre[hit] - ay[hit]) * (bx[hit] - ax[hit]) / (by[hit] - ay[hit])
        left[hit] = np.minimum(left[hit], x)
        right[hit] = np.maximum(right[hit], x)
    bad = ~np.isfinite(left)
    left[bad], right[bad] = 1, 0
    start = np.clip(np.ceil(left - 0.5), 0, width).astype(np.int64)
    stop = np.clip(np.floor(right - 0.5), -1, width - 1).astype(np.int64)
    count = np.maximum(0, stop - start + 1)
    which = np.repeat(np.arange(len(index)), count)
    if not len(which):
        return None
    column = start[which] + np.arange(len(which)) - np.repeat(np.cumsum(count) - count, count)
    triangle, line = index[which], row[which]
    a, b, c = tri[triangle, 0], tri[triangle, 1], tri[triangle, 2]
    px, py = column + 0.5, line + 0.5
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    area = np.where(area == 0, 1e-12, area)
    u = ((px - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (py - a[:, 1])) / area
    v = ((b[:, 0] - a[:, 0]) * (py - a[:, 1]) - (px - a[:, 0]) * (b[:, 1] - a[:, 1])) / area
    depth = a[:, 2] + u * (b[:, 2] - a[:, 2]) + v * (c[:, 2] - a[:, 2])
    return triangle, line * width + column, depth, u, v


def _cut_distance(axes, view_xy_depth, cut):
    """Signed distance of points given in view coordinates (right, up, out in mm) to the cut plane.
    Positive is the side that is taken away."""
    normal, offset = cut
    in_view = axes @ np.asarray(normal, dtype=float)
    return view_xy_depth @ in_view - offset


def draw(mesh: Mesh, camera="iso", size=(460, 340), *, bounds=None, scale=None, margin=0.10, display="solid",
         colours=None, face_colours=None, cut=None, centre=None, background=BACKGROUND) -> View:
    """One view. `bounds` (low, high) frames it, so before and after can share a frame. `cut` is
    ((nx, ny, nz), offset): material with n.p > offset is taken away and the cut face is coloured."""
    axes = camera_axes(camera)
    low, high = bounds if bounds is not None else mesh.bounds
    corners = np.array([[(low, high)[i][0], (low, high)[j][1], (low, high)[k][2]]
                        for i in (0, 1) for j in (0, 1) for k in (0, 1)]) @ axes.T
    width, height = size
    if centre is None:
        centre = (corners[:, :2].min(axis=0) + corners[:, :2].max(axis=0)) / 2
    else:
        centre = (axes @ np.asarray(centre, dtype=float))[:2]
    if scale is None:
        extent = np.maximum(corners[:, :2].max(axis=0) - corners[:, :2].min(axis=0), 1e-6)
        scale = min(width * (1 - 2 * margin) / extent[0], height * (1 - 2 * margin) / extent[1])
    w, h, k = width * SUPERSAMPLE, height * SUPERSAMPLE, scale * SUPERSAMPLE
    seen = mesh.points @ axes.T
    screen = np.empty_like(seen)
    screen[:, :, 0] = (seen[:, :, 0] - centre[0]) * k + w / 2
    screen[:, :, 1] = h / 2 - (seen[:, :, 1] - centre[1]) * k
    screen[:, :, 2] = seen[:, :, 2]

    depth = np.full(w * h, -np.inf)
    triangle = np.full(w * h, -1, dtype=np.int64)
    normal = np.zeros((w * h, 3))
    spans = _spans(screen, w, h) if display != "wireframe" else None
    if spans is not None:
        which, pixel, z, u, v = spans
        if cut is not None:
            spot = np.column_stack([((pixel % w) + 0.5 - w / 2) / k + centre[0],
                                    (h / 2 - (pixel // w) - 0.5) / k + centre[1], z])
            keep = _cut_distance(axes, spot, cut) <= 1e-6
            which, pixel, z, u, v = (a[keep] for a in (which, pixel, z, u, v))
        np.maximum.at(depth, pixel, z)
        top = z == depth[pixel]
        which, pixel, u, v = which[top], pixel[top], u[top], v[top]
        triangle[pixel] = which
        n = mesh.normals[which]
        normal[pixel] = n[:, 0] + u[:, None] * (n[:, 1] - n[:, 0]) + v[:, None] * (n[:, 2] - n[:, 0])

    image = np.empty((w * h, 3))
    image[:] = background
    hit = triangle >= 0
    if hit.any():
        tri = triangle[hit]
        n = normal[hit] @ axes.T
        length = np.linalg.norm(n, axis=1, keepdims=True)
        n = n / np.where(length == 0, 1, length)
        base = np.empty((len(tri), 3))
        if colours is not None and mesh.body is not None:
            base[:] = np.asarray(colours, dtype=float)[mesh.body[tri]]
        else:
            base[:] = colours[0] if colours else BODY
        for number, colour in (face_colours or {}).items():
            base[mesh.face[tri] == number] = colour
        if display == "hidden_edges":
            base[:] = background
            light = np.ones(len(tri))
        else:
            # A key light from the upper left and a soft fill from the viewer.
            key = np.clip(n @ np.array([-0.35, 0.55, 0.76]), 0, 1)
            light = 0.42 + 0.46 * key + 0.16 * np.clip(n[:, 2], 0, 1)
        shaded = np.clip(base * light[:, None], 0, 255)
        if cut is not None:
            # Looking at the inside of a wall means the material in front was cut: that is the cut face.
            inside = (mesh.normals[tri].sum(axis=1) @ axes[2]) < 0
            shaded[inside] = CUT
            yy, xx = np.divmod(np.flatnonzero(hit)[inside], w)
            hatch = (xx + yy) % (9 * SUPERSAMPLE) < SUPERSAMPLE
            rows = np.flatnonzero(inside)[hatch]
            shaded[rows] = np.asarray(CUT) * 0.72
            where = np.flatnonzero(hit)[inside]
            normal_v, offset = axes @ np.asarray(cut[0], dtype=float), cut[1]
            if abs(normal_v[2]) > 1e-6:
                px = ((where % w) + 0.5 - w / 2) / k + centre[0]
                py = (h / 2 - (where // w) - 0.5) / k + centre[1]
                depth[where] = (offset - normal_v[0] * px - normal_v[1] * py) / normal_v[2]
            triangle[where] = -2
        if display == "transparent":
            shaded = shaded * 0.35 + np.asarray(background) * 0.65
        image[hit] = shaded
    view = View(image.reshape(h, w, 3), triangle.reshape(h, w), depth.reshape(h, w), axes, scale,
                np.asarray(centre, dtype=float), (width, height))
    if display != "rendered":
        _draw_edges(view, mesh, cut, hidden={"transparent": 0.45, "wireframe": 1.0, "hidden_edges": 0.35}.get(display, 0))
    return view


def _draw_edges(view: View, mesh: Mesh, cut, hidden: float):
    h, w = view.triangle.shape
    k = view.scale * SUPERSAMPLE
    pieces = [(line[:-1], line[1:]) for _, line in mesh.edges if len(line) > 1]
    if not pieces:
        return
    start = np.concatenate([p[0] for p in pieces]) @ view.axes.T
    stop = np.concatenate([p[1] for p in pieces]) @ view.axes.T
    steps = np.ceil(np.linalg.norm((stop - start)[:, :2], axis=1) * k).astype(np.int64) + 1
    which = np.repeat(np.arange(len(steps)), steps)
    t = (np.arange(len(which)) - np.repeat(np.cumsum(steps) - steps, steps)) / np.maximum(1, steps[which] - 1)
    spot = start[which] + (stop - start)[which] * t[:, None]
    if cut is not None:
        spot = spot[_cut_distance(view.axes, spot, cut) <= 1e-6]
    x = ((spot[:, 0] - view.centre[0]) * k + w / 2).astype(np.int64)
    y = (h / 2 - (spot[:, 1] - view.centre[1]) * k).astype(np.int64)
    # An edge lies on its own faces, so the faces must not hide it: allow the depth a face can
    # change over one and a half pixels.
    slack = 3.0 / k + 1e-3
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        px, py = x + dx, y + dy
        inside = (px >= 0) & (px < w) & (py >= 0) & (py < h)
        px, py, z = px[inside], py[inside], spot[inside, 2]
        shown = z >= view.depth[py, px] - slack
        view.image[py[shown], px[shown]] = INK
        if hidden:
            back = ~shown
            view.image[py[back], px[back]] = view.image[py[back], px[back]] * (1 - hidden) + np.asarray(INK) * hidden


def finished(view: View):
    """The view as a Pillow image at its real size."""
    from PIL import Image
    h, w = view.triangle.shape
    s = SUPERSAMPLE
    small = view.image.reshape(h // s, s, w // s, s, 3).mean(axis=(1, 3))
    return Image.fromarray(np.clip(small, 0, 255).astype(np.uint8))


# ------------------------------------------------------------------------------ sheets
def font(size: int):
    from PIL import ImageFont
    return ImageFont.load_default(size)


def number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def add_dimensions(draw_on, view: View, bounds, corner=(0, 0)):
    """Overall width and height with arrows, on views that look along an axis."""
    low, high = (np.asarray(b, dtype=float) for b in bounds)
    corners = np.array([[(low, high)[i][0], (low, high)[j][1], (low, high)[k][2]]
                        for i in (0, 1) for j in (0, 1) for k in (0, 1)])
    flat = view.project(corners)
    x0, x1, y0, y1 = flat[:, 0].min(), flat[:, 0].max(), flat[:, 1].min(), flat[:, 1].max()
    ox, oy = corner
    text = font(13)
    size = np.abs(view.axes @ (high - low))
    y, x = oy + y1 + 13, ox + x1 + 13
    draw_on.line([(ox + x0, y), (ox + x1, y)], fill=DIM)
    for at, way in ((ox + x0, 1), (ox + x1, -1)):
        draw_on.line([(at, oy + y1 + 4), (at, y + 4)], fill=DIM)
        draw_on.polygon([(at, y), (at + way * 7, y - 3), (at + way * 7, y + 3)], fill=DIM)
    draw_on.text((ox + (x0 + x1) / 2, y + 3), number(size[0]), fill=INK, font=text, anchor="ma")
    draw_on.line([(x, oy + y0), (x, oy + y1)], fill=DIM)
    for at, way in ((oy + y0, 1), (oy + y1, -1)):
        draw_on.line([(ox + x1 + 4, at), (x + 4, at)], fill=DIM)
        draw_on.polygon([(x, at), (x - 3, at + way * 7), (x + 3, at + way * 7)], fill=DIM)
    draw_on.text((x + 5, oy + (y0 + y1) / 2), number(size[1]), fill=INK, font=text, anchor="lm")


def sheet(mesh: Mesh, title="", *, size=(900, 700), views=("iso", "front", "right", "top"), display="solid",
          colours=None, face_colours=None, cut=None, background=BACKGROUND):
    """Four sides on one picture, with the overall sizes. The three straight views share one scale."""
    from PIL import Image, ImageDraw
    width, height = size
    head, tile = 26, (width // 2, (height - 26) // 2)
    page = Image.new("RGB", size, background)
    pen = ImageDraw.Draw(page)
    low, high = mesh.bounds
    extent = high - low
    straight = [v for v in views if v != "iso"]
    room = (tile[0] - 110, tile[1] - 84)
    scale = min(min(room[0] / max(s[0], 1e-6), room[1] / max(s[1], 1e-6))
                for s in (np.abs(camera_axes(v) @ extent) for v in straight or ("front",)))
    for i, name in enumerate(views):
        corner = ((i % 2) * tile[0], head + (i // 2) * tile[1])
        flat = name in CAMERAS and name != "iso"
        view = draw(mesh, name, tile, scale=scale if flat else None, display=display, colours=colours,
                    face_colours=face_colours, cut=cut, background=background)
        page.paste(finished(view), corner)
        if flat:
            add_dimensions(pen, view, (low, high), corner)
        pen.text((corner[0] + 8, corner[1] + 5), name, fill=DIM, font=font(13))
    pen.line([(0, head), (width, head)], fill=(210, 214, 220))
    pen.line([(tile[0], head), (tile[0], height)], fill=(225, 228, 232))
    pen.line([(0, head + tile[1]), (width, head + tile[1])], fill=(225, 228, 232))
    sizes = " x ".join(number(v) for v in extent) + " mm"
    pen.text((8, 5), f"{title}   {sizes}".strip(), fill=INK, font=font(15))
    return page


def save(image, path: str) -> str:
    """A small PNG: these pictures have few colours, so a palette costs nothing you can see."""
    from PIL import Image
    image.quantize(128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(path, optimize=True)
    return path


# ------------------------------------------------------------------------------ for the tools
def render_file(model: str, output: str, *, views="iso", camera="iso", display="solid", dark=False,
                size=(900, 700)) -> dict:
    """What gary_render asks for: one view, or the four-sided sheet."""
    import os
    from PIL import Image  # noqa: F401 - a missing Pillow is reported before any work
    if display not in DISPLAYS:
        raise ValueError(f"display must be one of {', '.join(DISPLAYS)}")
    background = (30, 34, 40) if dark else BACKGROUND
    mesh = mesh_of_file(model)
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    if views == "sheet":
        page = sheet(mesh, os.path.splitext(os.path.basename(model))[0], size=size, display=display, background=background)
    else:
        page = finished(draw(mesh, camera, size, display=display, background=background))
    return {"png": save(page, output), "width": page.width, "height": page.height,
            "views": ["iso", "front", "right", "top"] if views == "sheet" else [camera], "triangles": len(mesh.face)}
