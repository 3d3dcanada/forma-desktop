"""Turn an exception from part code into the line, the plain reason, and what to do about it.

The approach (match the message, answer with the usual cause) and several of the hints follow
`tools/repair_hints.py` in build123d-mcp by pzfreo, Apache-2.0, commit 76ff47e. Rewritten for
GaryCAD's tools. See THIRD-PARTY.md.
"""
from __future__ import annotations

import re
import traceback

_HINTS = [
    (r"No module named|cannot import name", "Only build123d, bd_warehouse, numpy, trimesh, manifold3d and the "
     "Python standard library are installed. For threads and hardware see gary_find."),
    (r"'ShapeList'.*has no attribute", "This is a list of shapes, not one part. Start from Part() and add: "
     "part = Part() + Box(...) + Cylinder(...), or use .solids()."),
    (r"'NoneType'.*has no attribute", "A shape is None. After `with BuildPart() as p:` the result is `p.part`; "
     "an intersection of shapes that do not touch is also None."),
    (r"'(bool|int|float)' object is not callable", "This is a property, not a method: write shape.volume or "
     "shape.is_valid without brackets."),
    (r"cadquery|Workplane|\bcq\b", "This is CadQuery. build123d writes Box(w, d, h), moves with Pos(x, y, z) * shape, "
     "and combines with + and -."),
    (r"context requested|No active (builder|context)|must have an active", "This works inside `with BuildPart():` only, or needs "
     "an object: extrude(sketch, amount=5), fillet(part.edges(), 2)."),
    (r"[Ff]illet|[Cc]hamfer|BRep_API: command not done|StdFail_NotDone", "The radius is probably larger than the material "
     "next to an edge, or the edges meet a smooth curve. Try a smaller radius, pick fewer edges "
     "(part.edges().filter_by(Axis.Z)), or fillet before cutting holes."),
    (r"Location.*(argument|int|float)|incompatible.*Location", "Give positions as one tuple: Location((x, y, z)), or Pos(x, y, z)."),
    (r"unexpected keyword argument '(location|locations|position|pos|center|centre|at|origin|x|y|z)'", "A shape takes no place. "
     "Move it with Pos(x, y, z) * Cylinder(3, 10) and subtract it: part = Box(60, 40, 5) - Pos(10, 0, 0) * Cylinder(3, 5). "
     "Inside `with BuildPart():` write `with Locations((x, y)):` and Hole(3) below it."),
    (r"unexpected keyword argument '(\w+)'", "Check the name against the build123d docs: Box(length, width, height), "
     "Cylinder(radius, height), Cone(bottom_radius, top_radius, height), Hole(radius, depth), "
     "CounterBoreHole(radius, counter_bore_radius, counter_bore_depth, depth)."),
    (r"missing \d+ required positional", "A size is missing. build123d takes radii, not diameters, for Cylinder, Hole and Circle."),
    (r"exceeded .* s\b", "Something runs for ever or is very heavy. Cut repeated holes in one GridLocations, avoid "
     "the threads of bd_warehouse (domains.mechanisms.threads is quick), and check loops."),
    (r"list index out of range", "A selection came back shorter than expected. Print len(part.edges().filter_by(...)) first."),
    (r"no solid|empty|zero volume|null shape", "Nothing solid is left. Check that the shapes overlap: Box and Cylinder are "
     "centred on the origin unless align= says otherwise."),
]


def hint_for(message: str, names=()) -> str | None:
    for pattern, hint in _HINTS:
        if re.search(pattern, message):
            return hint
    match = re.search(r"name '(\w+)' is not defined", message)
    if match:
        import build123d
        name = match.group(1)
        if name == "text_on":
            return "Add `from garycad import text_on` at the top, and keep what it gives: part = text_on(part, face=..., text=...)."
        if hasattr(build123d, name):
            return "Add `from build123d import *` as the first line."
        from difflib import get_close_matches
        mine = get_close_matches(name, [n for n in names if not n.startswith("_") and not hasattr(build123d, n)], 1)
        if mine:
            return f"Did you mean {mine[0]}?"
        near = get_close_matches(name, [n for n in dir(build123d) if not n.startswith("_")], 3)
        return f"build123d has {', '.join(near)}." if near else "Define it before this line."
    match = re.search(r"'(\w+)' object has no attribute '(\w+)'", message)
    if match:
        import build123d
        from difflib import get_close_matches
        kind = getattr(build123d, match.group(1), None)
        near = get_close_matches(match.group(2), [n for n in dir(kind) if not n.startswith("_")], 3) if kind else []
        return f"{match.group(1)} has {', '.join(near)}." if near else None
    return None


class CodeError(RuntimeError):
    """Part code failed. `detail` has what the agent needs to fix it."""

    def __init__(self, message: str, detail: dict):
        super().__init__(message)
        self.detail = detail


def code_error(error: BaseException, code: str, filename: str, names=()) -> CodeError:
    kind, message = type(error).__name__, " ".join(str(error).split())
    if isinstance(error, SyntaxError):
        line, message = error.lineno, error.msg
    else:
        frames = [f for f in traceback.extract_tb(error.__traceback__) if f.filename == filename]
        line = frames[-1].lineno if frames else None
    lines = code.splitlines()
    source = lines[line - 1].strip() if line and line <= len(lines) else None
    from .limits import NotAllowed, memory_message
    if isinstance(error, MemoryError) or "bad_alloc" in message:
        error, message = MemoryError(), memory_message()
    reason = message if isinstance(error, (NotAllowed, MemoryError)) else f"{kind}: {message}" if message else kind
    where = f"line {line}: " if line else ""
    detail = {"line": line, "source": source, "reason": reason, "hint": hint_for(f"{kind}: {message} {source or ''}", names)}
    return CodeError(where + reason, {k: v for k, v in detail.items() if v is not None})
