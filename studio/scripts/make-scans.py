"""The three files of our own on the first screen: a figure, a bracket and a broken vase. All three are drawn here.

  ../.venv/bin/python scripts/make-scans.py                      writes apps/web/public/assets/samples/*.stl
  ../.venv/bin/python scripts/make-scans.py --fine <file.stl>    only the figure, with more than 500,000 triangles, for the tests
"""
import pathlib
import sys

import manifold3d as m3
import numpy as np

OUT = pathlib.Path(__file__).resolve().parents[1] / "apps/web/public/assets/samples"
FACET = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("more", "<u2")])


def write(path, points, triangles):
    rows = np.zeros(len(triangles), FACET)
    rows["corners"] = points[triangles]
    pathlib.Path(path).write_bytes(b"Made by 3D3D for GaryCAD".ljust(80) + len(rows).to_bytes(4, "little") + rows.tobytes())
    print(path, len(rows), "triangles")


def ball(p, at, size):
    """About how far a point is from an egg."""
    q = (p - at) / size
    far = np.sqrt((q * q).sum(-1))
    return (far - 1) * far / np.maximum(np.sqrt(((q / size) ** 2).sum(-1)), 1e-9)


def limb(p, a, b, ra, rb):
    """A rod with round ends that gets thinner."""
    a, b = np.array(a, float), np.array(b, float)
    t = np.clip(((p - a) @ (b - a)) / ((b - a) @ (b - a)), 0, 1)
    return np.linalg.norm(p - a - t[:, None] * (b - a), axis=-1) - (ra + (rb - ra) * t)


def blend(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0) / k
    return np.minimum(a, b) - h * h * k / 4


def fox(p):
    """A small fox that sits and looks ahead. Its left side is its right side."""
    p = p.copy()
    side = np.abs(p[:, 0])
    m = np.column_stack([side, p[:, 1], p[:, 2]])
    far = ball(p, [0, 4, 19], [14.5, 14, 19])                                   # body
    far = blend(far, ball(p, [0, -4, 27], [10, 9, 12]), 6)                      # chest
    far = blend(far, ball(m, [11, 3, 8.5], [7, 11, 8.5]), 4)                    # haunches
    far = blend(far, limb(m, [5.2, -8, 24], [5.4, -11, 3.4], 4, 3.4), 3)        # front legs
    far = blend(far, ball(m, [5.5, -13, 2.8], [3.7, 5, 3]), 2)                  # paws
    far = blend(far, ball(m, [12, -9, 2.6], [4, 6, 2.8]), 2)
    head = ball(p, [0, -5, 47], [13.5, 11.5, 11])
    head = blend(head, ball(m, [7.5, -8, 43.5], [6.5, 7, 6]), 4)                # cheeks
    head = blend(head, limb(p, [0, -13, 43.5], [0, -22, 42], 4.8, 2.2), 4)      # snout
    head = blend(head, ball(p, [0, -24.2, 43], [2, 1.7, 1.6]), 0.7)             # nose
    ear = limb(m, [8, -2, 54], [11.2, -1, 67], 5.2, 1.3)
    ear = np.maximum(ear, -limb(m, [8.4, -7.6, 55.5], [11, -4.6, 65], 3.2, 0.6))
    head = blend(head, ear, 2)
    head = np.maximum(head, -ball(m, [5.6, -15.6, 49], [2.7, 2.6, 3.3]))      # eyes
    head = np.minimum(head, ball(m, [5.4, -13.9, 48.9], [2, 1.9, 2.5]))
    far = blend(far, head, 4)
    t, at = np.linspace(0, 1, 5), np.linspace(0, 1, 25)                          # the tail goes around it
    way = np.column_stack([np.polyval(np.polyfit(t, line, 4), at) for line in ([2, 13, 21, 22, 15], [14, 18, 10, -3, -14], [7, 6.6, 7.2, 7.4, 6])])
    wide = np.interp(at, [0, 0.3, 0.6, 0.85, 1], [4, 5.6, 7, 5.2, 1.4])
    tail = np.min([limb(p, way[i], way[i + 1], wide[i], wide[i + 1]) for i in range(24)], axis=0)
    return blend(far, tail, 2)


def figure(step):
    box = (-32, -34, 0.0, 36, 34, 74)
    axes = [np.arange(box[i], box[i + 3] + step, step) for i in range(3)]
    values = np.stack([fox(np.column_stack([np.repeat(axes[0], len(axes[1])), np.tile(axes[1], len(axes[0])), np.full(len(axes[0]) * len(axes[1]), z)])).reshape(len(axes[0]), len(axes[1])) for z in axes[2]], 2)

    def at(x, y, z):                                                             # between the places that were worked out at once
        out = 0.0
        spot = [min(max((v - a[0]) / step, 0), len(a) - 1.001) for v, a in zip((x, y, z), axes)]
        low = [int(v) for v in spot]
        for i in (0, 1):
            for j in (0, 1):
                for k in (0, 1):
                    out += values[low[0] + i, low[1] + j, low[2] + k] * abs(1 - i - (spot[0] - low[0])) * abs(1 - j - (spot[1] - low[1])) * abs(1 - k - (spot[2] - low[2]))
        return -out

    made = m3.Manifold.level_set(at, box, step)
    made = made.trim_by_plane((0, 0, 1), 0.4).translate((0, 0, -0.4))            # flat where it sits
    made = max(made.decompose(), key=lambda one: one.volume())
    mesh = made.to_mesh()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)


def bracket():
    import build123d as b
    with b.BuildPart() as part:                                                  # two plates with round corners, and a rib between them
        with b.BuildSketch():
            b.RectangleRounded(60, 40, 8)
        b.extrude(amount=6)
        with b.BuildSketch(b.Plane.YZ.offset(-30)):
            with b.Locations((0, 26)):
                b.RectangleRounded(40, 60, 8)
        b.extrude(amount=6)
        b.split(bisect_by=b.Plane.XY)
        with b.BuildSketch(b.Plane.XY):
            with b.Locations((-20, 0)):
                b.Rectangle(20, 40)
        b.extrude(amount=6)
        with b.BuildSketch(b.Plane.XZ):
            b.Polygon((-25, 5), (12, 5), (-25, 42), align=None)
        b.extrude(amount=2.5, both=True)
        b.fillet(part.edges().filter_by(b.Axis.Y).filter_by(lambda e: abs(e.center().X + 24) < 0.01 and abs(e.center().Z - 6) < 0.01), 4)
        for y in (11, -11):
            with b.Locations(b.Plane((18, y, 6))):
                b.CounterSinkHole(2.75, 5.6)
            with b.Locations(b.Plane((-24, y, 46), z_dir=(1, 0, 0))):
                b.CounterSinkHole(2.75, 5.6)
    points, triangles = part.part.tessellate(0.05, 0.2)
    return np.array([list(point) for point in points]), np.array(triangles)


def vase():
    """Eight soft ribs that turn, with holes in the wall and crumbs beside it, as a bad scan has them."""
    around, up, high = 96, 54, 90.0
    def wall(radius_less, low):
        z = np.linspace(low, high, up)
        a = np.linspace(0, 2 * np.pi, around, endpoint=False)
        r = 22 + 8 * np.sin(z / high * np.pi * 1.25 + 0.35)[:, None] - radius_less + 1.4 * np.cos(8 * (a[None] + z[:, None] / 60))
        return np.stack([r * np.cos(a), r * np.sin(a), np.repeat(z[:, None], around, 1)], -1).reshape(-1, 3)
    outside, inside = wall(0, 0), wall(2.4, 3)
    points = np.vstack([outside, inside, [[0, 0, 0], [0, 0, 3]]])
    n, faces = around * up, []
    for j in range(up - 1):
        for i in range(around):
            a, b, c, d = j * around + i, j * around + (i + 1) % around, (j + 1) * around + (i + 1) % around, (j + 1) * around + i
            faces += [(a, b, c), (a, c, d), (n + a, n + c, n + b), (n + a, n + d, n + c)]
    top = (up - 1) * around
    for i in range(around):
        k = (i + 1) % around
        faces += [(top + i, top + k, n + top + k), (top + i, n + top + k, n + top + i), (2 * n, k, i), (2 * n + 1, n + i, n + k)]
    faces = np.array(faces)
    middle = points[faces].mean(1)
    gone = np.zeros(len(faces), bool)
    for spot, size in (((24, 12, 40), 3.4), ((-20, 18, 62), 2.6), ((5, -27, 25), 2.9)):
        gone |= np.linalg.norm(middle - spot, axis=1) < size + 1.5
    faces = faces[~gone]
    rng = np.random.default_rng(3)
    for _ in range(9):
        crumb = m3.Manifold.sphere(rng.uniform(0.5, 1.3), 10).translate(tuple(np.array([rng.uniform(30, 40) * np.cos(a := rng.uniform(0, 6.28)), 34 * np.sin(a), rng.uniform(2, 80)])))
        mesh = crumb.to_mesh()
        faces = np.vstack([faces, np.asarray(mesh.tri_verts) + len(points)])
        points = np.vstack([points, np.asarray(mesh.vert_properties)[:, :3]])
    return points, faces


if __name__ == "__main__":
    if "--fine" in sys.argv:
        write(sys.argv[sys.argv.index("--fine") + 1], *figure(0.285))
    else:
        write(OUT / "figure.stl", *figure(1.3))
        write(OUT / "bracket.stl", *bracket())
        write(OUT / "broken.stl", *vase())
