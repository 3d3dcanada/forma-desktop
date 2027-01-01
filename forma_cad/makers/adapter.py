# GaryCAD maker: adapter
# It prints standing on its larger end. Every slope inside and outside is 45 degrees or steeper.
from build123d import *

style = "smooth"  # Style
one = 40  # First hose or pipe
one_way = "over"  # The first end goes
other = 32  # Second hose or pipe
other_way = "in"  # The second end goes
long = 30  # How far each end goes on
wall = 2.4  # Wall thickness
room = 0.2  # Room for the fit
piece = "adapter"


def end(size, way):
    """The inside and the outside radius of an end: round the pipe, or in the hose."""
    if way == "over":
        return size / 2 + room, size / 2 + room + wall
    return size / 2 - room - wall, size / 2 - room


def turned(points):
    return revolve(Plane.XZ * make_face(Polyline(*points, close=True)), Axis.Z)


def gen_step():
    ends = sorted([(*end(one, one_way), one_way, one), (*end(other, other_way), other_way, other)], key=lambda e: -e[1])
    (a, A, a_way, a_size), (b, B, b_way, b_size) = ends
    if min(a, b) < 1.5:
        raise ValueError("There is no way through left. Take a thinner wall or a larger size")
    slope = max(abs(A - B), abs(a - b)) * 1.05 + 1
    ring, grip = A + 2.5, 0 if style == "smooth" else 7.5  # a ring to hold it by, where the hose stops
    low = long + grip
    high = low + slope
    top = high + long
    steps = 3 if style == "steps" else 1
    if style == "steps":
        if b_way == "over" or b - 2 * 1.5 < 1.5:
            raise ValueError("Steps need a second end that goes into a hose, at least 14 mm across" if b_way == "over" else "Steps need a larger second end")
    outer = [(A - 0.8, 0), (A, 0.8), (A, long)]
    if grip:
        outer += [(ring, long + 2.5), (ring, long + 5), (A, low)]
    outer += [(B, high)] if B < A - 0.01 else []
    if style == "steps":  # each step is 3 mm less across, for the next hose down
        each = long / steps
        for i in range(steps):
            outer += [(B - 1.5 * i, high + each * i + (0.75 if i else 0.01)), (B - 1.5 * i, high + each * (i + 1) - 0.75)]
        B, b = B - 1.5 * (steps - 1), b - 1.5 * (steps - 1)
        outer += [(B, top - 0.8), (B - 0.8, top)]
    elif style == "ribs" and b_way == "in":  # saw teeth that let a hose on and keep it there
        count = max(2, int(long / 7))
        each = (long - 2) / count
        for i in range(count):
            z = high + each * i
            outer += [(B, z + 0.01), (B, z + each * 0.35), (B + 0.8, z + each * 0.35 + 0.8), (B, z + each - 0.01)]
        outer += [(B, top - 0.8), (B - 0.8, top)]
    else:
        outer += [(B, top - 0.8), (B - 0.8, top)]
    return turned(outer + [(b, top), (b, high), (a, high - abs(a - b) * 1.05 - 0.5), (a, 0)])
