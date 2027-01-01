"""Letters on a part that is made by a script: one line writes on a flat face of it.

    from garycad import text_on
    part = text_on(part, face=part.faces().sort_by(Axis.Z)[-1], text="GaryCAD", height=8, depth=0.6)

`at` is how far to the right of the middle of the face, and how far above it, the middle of the text is, as somebody
sees it who reads it. On a side of the part up is up; on top and below, the text is read from left to right along X."""
from __future__ import annotations

from math import degrees

from build123d import Face, Location, Part, Plane, Vector
from cad.build123d import Angle, Bool, Enum, Faces, Length, feature
from OCP.gp import gp_Vec

from . import lettering
from .errors import InputError
from .occt import tight

ALIGN = ("left", "center", "right")


def way_of(face: Face) -> Plane:
    """The middle of a flat face, with X the way the text on it is read and Z out of the part. A hole in the face or a
    notch in its edge does not move the middle."""
    normal = face.normal_at()
    across = Vector(1, 0, 0) if abs(normal.Z) >= 0.97 else Vector(0, 0, 1).cross(normal)
    plane = Plane(origin=face.center(), x_dir=across - normal * across.dot(normal), z_dir=normal)
    left, low, _, right, high, _ = tight(plane.to_local_coords(face).wrapped)
    return Plane(origin=plane.from_local_coords(Vector((left + right) / 2, (low + high) / 2, 0)), x_dir=plane.x_dir, z_dir=normal)


@feature("Text", face=Faces(max=1), height=Length(min=0.1), depth=Length(min=0.01), raised=Bool(), font=Enum(list(lettering.FONTS)),
         align=Enum(ALIGN), turn=Angle())
def text_on(part, face, text, at=(0, 0), height=8, depth=0.6, raised=False, font="plain", align="center", turn=0):
    """`part` with the text sunk into one of its flat faces, or standing up from it. FONTS: plain, stencil, slab, mono, script."""
    face = face if isinstance(face, Face) else list(face)[0]
    if face.geom_type.name != "PLANE":
        raise InputError("text goes on a flat face", hint="Give a flat face of the part.")
    if not isinstance(text, str) or not text.strip():
        raise InputError("text must say something")
    place = way_of(face)
    spot = place.from_local_coords(Vector(float(at[0]), float(at[1]), 0))
    turned = Location(Plane(origin=spot, x_dir=place.x_dir, z_dir=place.z_dir)) * Location((0, 0, 0), (0, 0, float(turn)))
    axis = gp_Vec()
    angle, = turned.wrapped.Transformation().GetRotation().GetVectorAndAngle(axis)
    return _finished(part, lettering.on_body(
        part.wrapped, {"text": text, "letter_height": float(height), "depth": float(depth), "font": font, "align": align},
        {"pos": [spot.X, spot.Y, spot.Z], "rot": {"axis": [axis.X(), axis.Y(), axis.Z()], "angle_deg": degrees(angle)}},
        "fuse" if raised else "cut"))


def _finished(part, made) -> Part:
    """What was made, under the name and in the colour of the part."""
    whole = Part(lettering.together(lettering.solids(made)))
    whole.label, whole.color = part.label, part.color
    return whole
