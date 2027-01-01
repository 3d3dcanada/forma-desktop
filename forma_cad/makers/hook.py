# GaryCAD maker: hook
# It prints lying on its side: no supports, and the layers run along the hook.
from build123d import *

style = "wall"  # Style
reach = 30  # How far it stands out
lip = 18  # How high the tip goes up
tall = 60  # Tall
wide = 16  # Wide
thick = 5  # Thickness
door = 40  # Thickness of the door
screw = "M4"  # Screws
piece = "hook"

HOLES = {"M3": (3.4, 6.72), "M4": (4.5, 8.96), "M5": (5.5, 11.2)}  # through, and the flat head
hole, head = HOLES[screw]
sink = (head - hole) / 2
half = thick / 2
UP = (Align.CENTER, Align.CENTER, Align.MIN)


def stroke(*points, turn=0.0):
    """A band of the thickness of the hook along these points, round where it turns."""
    line = FilletPolyline(*points, radius=turn) if turn and len(points) > 2 else Polyline(*points)
    return trace(line, line_width=thick)


def disc(x, y):
    return Pos(x, y) * Circle(half)


def soft(plan, inside):
    """Rounds the hollow corners, where a hook would break."""
    try:
        round_ = offset(offset(plan, inside), -inside)
        return round_ if len(round_.faces()) == 1 else plan
    except Exception:
        return plan


def gen_step():
    if min(reach, lip) < thick + 2:
        raise ValueError(f"The hook has to stand out and go up at least {thick + 2:g} mm")
    turn = min(0.8 * reach / 2, lip * 0.8, 14) + half
    turn = min(turn, reach - 0.1 if style == "wall" else reach / 2 - 0.05, lip - 0.1)
    screws = []  # (x, y, which way the head looks)
    if style == "door":
        room, back = door + 0.6 + thick, min(40, max(20, 0.5 * tall))
        plan = stroke((reach, lip), (reach, 0), (0, 0), (0, tall), (-room, tall), (-room, tall - back), turn=min(turn, 0.45 * room, half + 3))
        plan += disc(reach, lip) + disc(-room, tall - back)
    elif style == "desk":
        far = head / 2 + 4
        across = reach + 2 * far + 2 * thick
        plan = stroke((0, 0), (0, -tall), (reach, -tall), (reach, lip - tall), turn=turn) + disc(reach, lip - tall)
        plan += Pos(0, 0) * Rectangle(across, thick, align=(Align.CENTER, Align.CENTER)) + disc(-across / 2, 0) + disc(across / 2, 0)
        if tall < lip + head + 8:
            raise ValueError(f"The hook has to hang at least {lip + head + 8:.0f} mm down, so that a hand can get in")
        screws = [(x, 0, -90) for x in (-across / 2 + far - 2, across / 2 - far + 2)]
    else:
        low = head + 7
        if tall < low + lip + head + 4:
            raise ValueError(f"The plate has to be at least {low + lip + head + 4:.0f} mm tall, so that a screwdriver can reach the screws")
        plan = stroke((0, 0), (0, tall)) + disc(0, 0) + disc(0, tall)
        if style == "headphones":  # a wide back for the band to lie on
            over = RadiusArc((0, low), (reach, low), -1.1 * reach)
            plan += trace(over, line_width=thick) + stroke((reach, low), (reach + 0.35 * lip, low + lip)) + disc(reach, low) + disc(reach + 0.35 * lip, low + lip)
        else:
            plan += stroke((0, low), (reach, low), (reach, low + lip), turn=turn) + disc(reach, low + lip)
        screws = [(0, head / 2, 0), (0, tall - head / 2 - 1, 0)]
    if screws and thick < sink + 1.2:
        raise ValueError(f"{screw} needs a hook at least {sink + 1.2:.1f} mm thick")
    if screws and wide < head + 3:
        raise ValueError(f"{screw} needs a hook at least {head + 3:.0f} mm wide")
    plan = soft(plan, 0.8 * thick)
    body = extrude(plan, wide)
    for size in (min(1.6, thick / 3), 0.8, 0.4):
        try:
            eased = chamfer(body.edges().group_by(Axis.Z)[0], min(size, 1))
            eased = fillet(eased.edges().group_by(Axis.Z)[-1], size)
            if eased.is_valid and len(eased.solids()) == 1:
                body = eased
                break
        except Exception:
            continue
    else:
        raise ValueError("These sizes leave no room for round edges. Make it thicker")
    # A lying hole gets a pointed top, as a round one sags there.
    drop = lambda across: Circle(across / 2) + Rot(0, 0, 45) * Pos(across / 4, across / 4) * Rectangle(across / 2, across / 2)
    for x, y, way in screws:
        at = Pos(x, y, wide / 2) * Rot(0, 0, way) * Rot(0, 90, 0) * Rot(0, 0, 90)
        body -= at * extrude(drop(hole), 2 * thick, both=True)
        body -= at * Pos(0, 0, half - sink) * Cone(hole / 2, head / 2, sink, align=UP)
        body -= at * Pos(0, 0, half) * extrude(drop(head), thick)  # where the hook swings into the plate
    return body
