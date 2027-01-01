# GaryCAD maker: handle
# It prints lying on its side. The screws come from behind, through the door.
from build123d import *

style = "bow"  # Style
apart = "96"  # Between the screws
own = 160  # My own distance
tall = 30  # How far it stands out
thick = 10  # Thickness
wide = 14  # Wide
hold = "thread"  # The screws, M4
piece = "handle"

HOLE, LONG = {"thread": (3.3, 11), "insert": (5.6, 9.1)}[hold]  # an M4 cuts its own thread, or a brass insert goes in
far = own if apart == "own" else float(apart)
FOOT = max(thick, HOLE + 5)  # across, where it stands on the door
round_ = min(tall - thick / 2 - LONG + 1, 0.24 * far, 22)
leg = min(LONG - 3, tall / 3)  # of the bow: straight up as far as the screws go


def soft(plan, out, into):
    """Rounds the corners that stand out, and the hollow ones."""
    return offset(offset(offset(plan, -out) if out else plan, out + into), -into)


def outline():
    x, y = far / 2, tall - thick / 2
    if style == "bow":
        # One sweep from foot to foot.
        arch = lambda half, high: EllipticalCenterArc((0, leg), half, high - leg, arc_size=180)
        out, into = x + FOOT / 2, x - FOOT / 2
        return make_face(arch(out, tall) + Polyline((out, leg), (out, 0), (into, 0), (into, leg)) + arch(into, tall - thick) + Polyline((-into, leg), (-into, 0), (-out, 0), (-out, leg)))
    bar = trace(FilletPolyline((-x, 0), (-x, y), (x, y), (x, 0), radius=round_), line_width=thick)
    if FOOT > thick:
        bar += [Pos(s * x, 0) * Rectangle(FOOT, LONG + 1, align=(Align.CENTER, Align.MIN)) for s in (-1, 1)]
    if style == "fingers":  # four hollows below, one for a finger each
        free = far - 2 * round_ - thick
        count = max(1, min(4, int(free / 20)))
        if free < 20:
            raise ValueError("Four fingers need the screws farther apart")
        each = free / count
        ball = (each * each / 4 + 2.2 ** 2) / 4.4
        bar += Pos(0, tall - thick - 1) * Rectangle(free + 2, 3, align=(Align.CENTER, Align.MIN))
        bar -= [Pos((i - (count - 1) / 2) * each, tall - thick - 1 - ball + 2.2) * Circle(ball) for i in range(count)]
        bar = soft(bar, min(2.5, thick / 3), 3) + [Pos(s * x, 0) * Rectangle(FOOT, 6, align=(Align.CENTER, Align.MIN)) for s in (-1, 1)]
    if style == "steps":  # a straight one on two wide feet
        bar += [Pos(s * x, 0) * Rectangle(FOOT + 8, 5, align=(Align.CENTER, Align.MIN)) for s in (-1, 1)]
        bar = soft(bar, 0, 2)
    return bar


def gen_step():
    if tall < thick + 14:
        raise ValueError(f"A hand needs room: let it stand out at least {thick + 14:g} mm")
    if wide < HOLE + 4:
        raise ValueError(f"The screws need a handle at least {HOLE + 4:.0f} mm wide")
    body = extrude(outline(), wide)
    # The faces that stand on the door stay flat; all the rest is soft to hold.
    free = lambda some: [one for one in some if one.bounding_box().max.Y > 0.01]
    for size in (min(1.8 if style == "steps" else 3, wide / 4, thick / 3), 1.6, 1, 0.6):
        try:
            eased = fillet(free(body.edges().group_by(Axis.Z)[-1]), size)
            eased = chamfer(free(eased.edges().group_by(Axis.Z)[0]), min(size, 1.4))
            if eased.is_valid and len(eased.solids()) == 1:
                body = eased
                break
        except Exception:
            continue
    else:
        raise ValueError("These sizes leave no room for round edges. Make it thicker or wider")
    drop = Circle(HOLE / 2) + Rot(0, 0, 45) * Pos(HOLE / 4, HOLE / 4) * Rectangle(HOLE / 2, HOLE / 2)
    body -= [Pos(s * far / 2, 0, wide / 2) * Rot(-90, 0, 0) * Rot(0, 0, 180) * extrude(drop, min(LONG, leg + 1.5) if style == "bow" else LONG) for s in (-1, 1)]
    return Rot(0, 0, 180) * body  # with its front to the front
