// The shapes of the shelf that are short scripts: drawn flat and made thick, or turned round. The numbers at the top are their
// sizes. Each stands on nought with its middle at nought, and forma_cad/tests/test_shelf.py checks every volume against a sum.

const START = "from build123d import *\n";
const MATHS = "from math import acos, atan2, cos, hypot, pi, radians, sin, sqrt, tan\n\nfrom build123d import *\n";
/** `sizes` are lines like "width = 30  # Width"; the body of gen_step follows. */
const script = (sizes: string, body: string, head = MATHS) => `${head}\n${sizes.trim()}\n\n\ndef gen_step():\n${body.replace(/^\n|\s+$/g, "")}\n`;

export const SHAPE_SCRIPTS = {
  star: script(`
points_count = 5  # Points
width = 30  # Width over the points
inside = 13  # Width over the inner corners
height = 6  # Thickness`, `
    if inside >= width:
        raise ValueError("The inner corners have to lie further in than the points")
    corners = [Vector(0, (width if i % 2 == 0 else inside) / 2).rotate(Axis.Z, 180 * i / points_count) for i in range(2 * points_count)]
    return extrude(make_face(Polyline(*corners, close=True)), height)`),

  heart: script(`
width = 30  # Width
height = 6  # Thickness`, `
    side = width / (1 + sqrt(0.5))
    far = side * sqrt(0.5)
    tip, left, right, dip = Vector(0, -far), Vector(-far, 0), Vector(far, 0), Vector(0, far)
    lines = [Line(tip, right), ThreePointArc(right, Vector(far, far), dip), ThreePointArc(dip, Vector(-far, far), left), Line(left, tip)]
    shape = extrude(make_face(lines), height)
    box = shape.bounding_box()
    return Pos(0, -box.center().Y, 0) * shape`),

  arrow: script(`
length = 40  # Length
width = 22  # Width of the head
head = 16  # Length of the head
shaft = 9  # Width of the shaft
height = 5  # Thickness`, `
    if head >= length or shaft >= width:
        raise ValueError("The head has to be shorter than the arrow and wider than its shaft")
    half, neck = length / 2, length / 2 - head
    way = [(-half, -shaft / 2), (neck, -shaft / 2), (neck, -width / 2), (half, 0), (neck, width / 2), (neck, shaft / 2), (-half, shaft / 2)]
    return extrude(make_face(Polyline(*way, close=True)), height)`),

  ring_part: script(`
outside = 40  # Outside diameter
inside = 24  # Inside diameter
angle = 120  # Angle
height = 8  # Height`, `
    if inside >= outside or not 0 < angle < 360:
        raise ValueError("The inside has to be smaller than the outside, and the angle between 0 and 360")
    return Rot(0, 0, 90 - angle / 2) * revolve(Plane.XZ * make_face(Polyline((inside / 2, 0), (outside / 2, 0), (outside / 2, height), (inside / 2, height), close=True)), Axis.Z, angle)`),

  pie: script(`
diameter = 40  # Diameter
angle = 60  # Angle
height = 8  # Height`, `
    if not 0 < angle < 360:
        raise ValueError("The angle has to be between 0 and 360")
    return Rot(0, 0, 90 - angle / 2) * revolve(Plane.XZ * make_face(Polyline((0, 0), (diameter / 2, 0), (diameter / 2, height), (0, height), close=True)), Axis.Z, angle)`),

  plus: script(`
width = 30  # Width
arm = 10  # Width of an arm
height = 8  # Thickness`, `
    if arm >= width:
        raise ValueError("An arm has to be narrower than the whole")
    a, b = arm / 2, width / 2
    way = [(a, a), (a, b), (-a, b), (-a, a), (-b, a), (-b, -a), (-a, -a), (-a, -b), (a, -b), (a, -a), (b, -a), (b, a)]
    return extrude(make_face(Polyline(*way, close=True)), height)`),

  hexagon: script(`
width = 30  # Width over the flats
hole = 10  # Hole, 0 for none
height = 5  # Thickness`, `
    if hole >= width:
        raise ValueError("The hole is wider than the plate")
    plate = RegularPolygon(width / 2, 6, major_radius=False)
    return extrude(plate - Circle(hole / 2) if hole > 0 else plate, height)`, START),

  half_ring: script(`
width = 40  # Width
thickness = 8  # Thickness`, `
    if 2 * thickness >= width:
        raise ValueError("It is too thick to leave an opening")
    round = Pos((width - thickness) / 2, 0, 0) * Circle(thickness / 2)
    return revolve(round, Axis.Y, -180)`, START),

  arch: script(`
width = 40  # Width
depth = 12  # Depth
height = 30  # Height
opening = 24  # Width of the opening
opening_height = 22  # Height of the opening`, `
    if opening >= width or opening_height >= height or opening_height <= opening / 2:
        raise ValueError("The opening has to fit in the arch, and to be higher than half its width")
    low, r = opening_height - opening / 2, opening / 2
    lines = [Polyline((-r, 0), (-width / 2, 0), (-width / 2, height), (width / 2, height), (width / 2, 0), (r, 0), (r, low)), ThreePointArc((r, low), (0, opening_height), (-r, low)), Line((-r, low), (-r, 0))]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(lines), depth)`, START),

  stairs: script(`
width = 20  # Width
depth = 40  # Depth
height = 24  # Height
steps_count = 4  # Steps`, `
    n, tread, rise = steps_count, depth / steps_count, height / steps_count
    way = [(-depth / 2, 0)] + [at for i in range(n) for at in ((-depth / 2 + i * tread, (i + 1) * rise), (-depth / 2 + (i + 1) * tread, (i + 1) * rise))] + [(depth / 2, 0)]
    return Pos(-width / 2, 0, 0) * extrude(Plane.YZ * make_face(Polyline(*way, close=True)), width)`, START),

  l_bar: script(`
width = 20  # Width
depth = 40  # Length
height = 20  # Height
wall = 4  # Wall`, `
    if wall >= min(width, height):
        raise ValueError("The wall is too thick")
    x = width / 2
    way = [(-x, 0), (x, 0), (x, wall), (wall - x, wall), (wall - x, height), (-x, height)]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(Polyline(*way, close=True)), depth)`, START),

  t_bar: script(`
width = 24  # Width
depth = 40  # Length
height = 20  # Height
wall = 4  # Wall`, `
    if wall >= min(width, height):
        raise ValueError("The wall is too thick")
    x, a = width / 2, wall / 2
    way = [(-x, 0), (x, 0), (x, wall), (a, wall), (a, height), (-a, height), (-a, wall), (-x, wall)]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(Polyline(*way, close=True)), depth)`, START),

  u_bar: script(`
width = 24  # Width
depth = 40  # Length
height = 20  # Height
wall = 4  # Wall`, `
    if 2 * wall >= width or wall >= height:
        raise ValueError("The wall is too thick")
    x = width / 2
    way = [(-x, 0), (x, 0), (x, height), (x - wall, height), (x - wall, wall), (wall - x, wall), (wall - x, height), (-x, height)]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(Polyline(*way, close=True)), depth)`, START),

  i_bar: script(`
width = 20  # Width
depth = 40  # Length
height = 24  # Height
wall = 4  # Wall`, `
    if wall >= width or 2 * wall >= height:
        raise ValueError("The wall is too thick")
    x, a = width / 2, wall / 2
    half = [(x, 0), (x, wall), (a, wall), (a, height - wall), (x, height - wall), (x, height)]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(Polyline(*half, *[(-p, q) for p, q in reversed(half)], close=True)), depth)`, START),

  egg: script(`
width = 22  # Width
height = 30  # Height`, `
    r, low = width / 2, 0.42 * height
    lines = [EllipticalCenterArc((0, low), r, low, 270, arc_size=90), EllipticalCenterArc((0, low), r, height - low, 0, arc_size=90), Line((0, height), (0, 0))]
    return revolve(Plane.XZ * make_face(lines), Axis.Z)`, START),

  dish: script(`
width = 50  # Width at the top
foot = 24  # Width at the foot
height = 14  # Height
wall = 2  # Wall`, `
    a, b = width / 2, foot / 2
    if b >= a or wall >= height:
        raise ValueError("The foot has to be narrower than the top, and the wall thinner than the dish is high")
    up = (a * a - b * b + height * height) / (2 * height)  # the middle of the ball that the wall is part of
    outer = hypot(b, up)
    inner = outer - wall
    if up - wall <= -inner or inner * inner <= (wall - up) ** 2:
        raise ValueError("The wall is too thick for this dish")
    def at(ball, z):
        return sqrt(ball * ball - (z - up) ** 2), z
    lines = [Line((0, 0), at(outer, 0)), ThreePointArc(at(outer, 0), at(outer, height / 2), at(outer, height)), Line(at(outer, height), at(inner, height)),
             ThreePointArc(at(inner, height), at(inner, (height + wall) / 2), at(inner, wall)), Line(at(inner, wall), (0, wall)), Line((0, wall), (0, 0))]
    return revolve(Plane.XZ * make_face(lines), Axis.Z)`),

  round_cone: script(`
width = 22  # Bottom diameter
tip = 7  # Diameter of the tip
height = 26  # Height`, `
    r, foot, up = tip / 2, width / 2, height - tip / 2
    if tip >= width or up <= 0:
        raise ValueError("The tip has to be smaller than the bottom and lower than the cone")
    turn = atan2(-up, foot) + acos(r / hypot(foot, up))  # where the side runs into the ball
    on, top = (r * cos(turn), up + r * sin(turn)), (0, height)
    half = (turn + pi / 2) / 2
    lines = [Line((0, 0), (foot, 0)), Line((foot, 0), on), ThreePointArc(on, (r * cos(half), up + r * sin(half)), top), Line(top, (0, 0))]
    return revolve(Plane.XZ * make_face(lines), Axis.Z)`),

  spring: script(`
width = 20  # Outside diameter
wire = 2.5  # Wire
height = 30  # Height
turns = 6  # Turns`, `
    pitch, middle = (height - wire) / turns, (width - wire) / 2
    if pitch <= wire * 1.02 or middle <= wire / 2:
        raise ValueError("The turns touch one another: take fewer turns, a thinner wire or more height")
    path = Edge.make_helix(pitch, height - wire, middle)
    return Pos(0, 0, wire / 2) * sweep(Plane(origin=path @ 0, z_dir=path % 0) * Circle(wire / 2), path, is_frenet=True)`, START),

  screw_thread: script(`
width = 12  # Diameter
pitch = 1.75  # Pitch
height = 25  # Length
room = 0  # Room all round, 0.2 for a hole that prints`, `
    return thread(width, pitch, height, clearance=room)`, "from build123d import *\nfrom domains.mechanisms.threads import thread\n"),

  funnel: script(`
width = 50  # Width at the top
neck = 12  # Width of the neck
height = 45  # Height
neck_height = 18  # Height of the neck
wall = 2  # Wall`, `
    a, b = width / 2, neck / 2
    if b >= a or wall >= b or neck_height >= height:
        raise ValueError("The neck has to be narrower than the top, lower than the funnel and wider than its two walls")
    way = [(b - wall, 0), (b, 0), (b, neck_height), (a, height), (a - wall, height), (b - wall, neck_height)]
    return revolve(Plane.XZ * make_face(Polyline(*way, close=True)), Axis.Z)`, START),

  slanted_box: script(`
width = 30  # Width
depth = 24  # Depth
height = 20  # Height at the back
front = 8  # Height at the front`, `
    y = depth / 2
    return Pos(-width / 2, 0, 0) * extrude(Plane.YZ * make_face(Polyline((-y, 0), (y, 0), (y, height), (-y, front), close=True)), width)`, START),

  diamond: script(`
width = 26  # Width over the corners
height = 22  # Height
table = 15  # Width of the flat top
sides = 8  # Sides`, `
    if table >= width:
        raise ValueError("The flat top has to be narrower than the whole")
    girdle = 0.68 * height
    def ring(across, z):
        return [Vector(across / 2, 0, z).rotate(Axis.Z, 360 * i / sides) for i in range(sides)]
    wide, top, tip = ring(width, girdle), ring(table, height), Vector(0, 0, 0)
    faces = [Polygon3D(top)]
    for i in range(sides):
        j = (i + 1) % sides
        faces += [Polygon3D([tip, wide[j], wide[i]]), Polygon3D([wide[i], wide[j], top[j], top[i]])]
    body = Solid(Shell(faces))
    return Part() + (body if body.volume > 0 else Solid(body.wrapped.Reversed()))


def Polygon3D(corners):
    return Face(Wire.make_polygon(corners, close=True))`, START),

  dome: script(`
width = 34  # Outside diameter
wall = 2  # Wall`, `
    a, b = width / 2, width / 2 - wall
    if b <= 0:
        raise ValueError("The wall is too thick")
    s = sqrt(0.5)
    lines = [Line((b, 0), (a, 0)), ThreePointArc((a, 0), (a * s, a * s), (0, a)), Line((0, a), (0, b)), ThreePointArc((0, b), (b * s, b * s), (b, 0))]
    return revolve(Plane.XZ * make_face(lines), Axis.Z)`),

  honeycomb: script(`
width = 60  # Width
depth = 45  # Depth
height = 4  # Thickness
cell = 7  # Width of a cell
wall = 1.6  # Wall between the cells
rim = 3  # Rim`, `
    across, up = cell + wall, (cell + wall) * sqrt(0.75)
    corner = cell / sqrt(3)
    x, y = width / 2 - rim - cell / 2, depth / 2 - rim - corner
    if x < 0 or y < 0:
        raise ValueError("Not one cell fits in the rim")
    rows, columns = int(y / up + 1e-6), int(x / across + 1) + 1
    middles = [((i + (0.5 if row % 2 else 0)) * across, row * up) for row in range(-rows, rows + 1) for i in range(-columns, columns)]
    middles = [at for at in middles if abs(at[0]) <= x + 1e-6]
    if len(middles) > 1500:
        raise ValueError("That is more than 1500 cells. Make them larger")
    outside = Wire.make_rect(width, depth)
    cells = [Wire.make_polygon([(p + corner * sin(radians(60 * k)), q + corner * cos(radians(60 * k))) for k in range(6)], close=True) for p, q in middles]
    return Part() + Solid.extrude(Face(outside, cells), (0, 0, height))`),

  grid: script(`
width = 60  # Width
depth = 45  # Depth
height = 4  # Thickness
bar = 2.5  # Width of a bar
columns = 6  # Openings across
rows = 4  # Openings deep`, `
    x, y = (width - bar) / columns - bar, (depth - bar) / rows - bar
    if min(x, y) <= 0:
        raise ValueError("The bars fill the openings: take fewer of them or thinner bars")
    corners = [(bar - width / 2 + i * (x + bar), bar - depth / 2 + j * (y + bar)) for i in range(columns) for j in range(rows)]
    openings = [Wire.make_polygon([(p, q), (p + x, q), (p + x, q + y), (p, q + y)], close=True) for p, q in corners]
    return Part() + Solid.extrude(Face(Wire.make_rect(width, depth), openings), (0, 0, height))`, START),

  wave: script(`
width = 60  # Width
depth = 40  # Depth
wave_length = 20  # From one wave to the next
wave_height = 6  # Height of a wave
thickness = 2  # Thickness`, `
    n = max(16, min(400, round(width / wave_length * 16)))
    low = [(width * (i / n - 0.5), wave_height / 2 * (1 - cos(2 * pi * width * (i / n - 0.5) / wave_length))) for i in range(n + 1)]
    high = [(x, z + thickness) for x, z in low]
    lines = [Spline(*low), Line(low[-1], high[-1]), Spline(*reversed(high)), Line(high[0], low[0])]
    return Pos(0, depth / 2, 0) * extrude(Plane.XZ * make_face(lines), depth)`),
};
