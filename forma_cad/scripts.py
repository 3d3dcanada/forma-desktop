"""The text of a part script: which function makes the part, the sizes in it a person can change, and
the steps it takes. Read from the syntax, so nothing of the script runs here. No kernel import."""
from __future__ import annotations

import ast
import re

from .catalogue import is_number
from .errors import InputError

# The build123d calls a person would call a step of the part.
STEPS = {"Box": "box", "Cylinder": "cylinder", "Sphere": "sphere", "Cone": "cone", "Torus": "torus", "Wedge": "wedge",
         "Hole": "hole", "CounterBoreHole": "hole", "CounterSinkHole": "hole", "extrude": "extrude", "revolve": "revolve",
         "loft": "loft", "sweep": "sweep", "fillet": "fillet", "chamfer": "chamfer", "offset": "shell", "mirror": "mirror",
         "split": "split", "text_on": "text", "make_brake_formed": "sheet", "thicken": "thicken", "draft": "draft",
         "GridLocations": "pattern", "PolarLocations": "pattern"}


# The decorators of the cad library that make a function a model: `@model`, or a file the model writes.
MODEL_MARKS = {"model", "xbf", "step", "glb", "stl", "threemf", "dxf"}


def _parse(code: str) -> ast.Module:
    try:
        return ast.parse(code)
    except SyntaxError as exc:
        raise InputError(f"line {exc.lineno}: the script is not valid Python: {exc.msg}",
                         hint="Correct that line and send it again.") from None


def find_entry(code: str, entry: str | None = None, prefer: str | None = None) -> str:
    """The function that returns the part: the one named, `gen_step`, or the script's only `@model`."""
    functions = {node.name: node for node in _parse(code).body if isinstance(node, ast.FunctionDef)}
    if entry is not None:
        if entry in functions:
            return entry
        raise InputError(f"the script has no function called {entry!r}",
                         hint=f"It has {', '.join(functions)}." if functions else "Put the part in a function gen_step().")
    if "gen_step" in functions:
        return "gen_step"
    models = [name for name, node in functions.items()
              if any(_name(mark).split(".")[-1] in MODEL_MARKS for mark in node.decorator_list)]
    if prefer in models or prefer in functions and not models:
        return prefer
    if len(models) == 1:
        return models[0]
    raise InputError("the script does not say which function makes the part" if not models else
                     f"the script has {len(models)} models: {', '.join(models)}",
                     hint="Name it gen_step(), and have it return the finished part." if not models else "Give entry with one of them.")


def _name(node) -> str:
    if isinstance(node, ast.Call):
        return _name(node.func)
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def _sizes(code: str, entry: str | None = None) -> dict[str, ast.expr]:
    """name -> the number it is set to, for every `NAME = 12.5` at the top of the script, and for the
    numbers the function that makes the part starts from: its own `width = 40`, and `def plate(width=40)`.
    A name that is set twice is left out: changing one of them might change nothing."""
    tree, found, twice = _parse(code), {}, set()
    try:
        entry = find_entry(code, entry)
    except InputError:
        entry = None
    made_by = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == entry), None)
    given = []
    for node in tree.body:
        given += _set_here(node)
    if made_by is not None:
        args = made_by.args
        given += [(arg.arg, value) for arg, value in zip([*args.posonlyargs, *args.args][::-1], args.defaults[::-1])][::-1]
        given += [(arg.arg, value) for arg, value in zip(args.kwonlyargs, args.kw_defaults) if value is not None]
        for node in made_by.body:
            given += _set_here(node)
        stored = [node.id for node in ast.walk(made_by) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)]
        stored += [arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
        twice = {name for name in stored if stored.count(name) > 1}         # a count that a loop goes on with
    for name, value in given:
        if _number(value) is not None:
            if name in found:
                twice.add(name)
            found[name] = value
    return {name: value for name, value in found.items() if name not in twice}


def _set_here(node) -> list[tuple[str, ast.expr]]:
    """(name, value) for each name one line sets: `a = 1`, `a: float = 1`, `a, b = 1, 2`."""
    target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else \
        node.target if isinstance(node, ast.AnnAssign) else None
    pairs = [(target, node.value)] if target is not None else []
    if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple) and len(target.elts) == len(node.value.elts):
        pairs = list(zip(target.elts, node.value.elts))
    return [(one.id, value) for one, value in pairs if isinstance(one, ast.Name)]


def _number(node):
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node, sign = node.operand, -1
    if isinstance(node, ast.Constant) and is_number(node.value):
        return sign * node.value
    return None


def _comment(line: str, after: int) -> str | None:
    """The words of a short comment that ends a line, after that column. The syntax tree counts in bytes."""
    said = re.fullmatch(r"\s*,?\s*#\s*(.{1,60}?)\s*", line.encode()[after:].decode("utf-8", "replace"))
    return said[1][:1].upper() + said[1][1:] if said else None


def dimensions(code: str, entry: str | None = None) -> list[dict]:
    try:
        lines, sizes = code.splitlines(), _sizes(code, entry)
    except InputError:
        return []
    return [{"name": name, "label": _comment(lines[node.end_lineno - 1], node.end_col_offset) or name.replace("_", " ").strip().capitalize(),
             "value": _number(node), "line": node.lineno} for name, node in sizes.items()]


def features(code: str, entry: str) -> list[dict]:
    """The steps the script takes, in the order they are written. A comment that ends a step's line is its name."""
    try:
        body = next((node for node in _parse(code).body if isinstance(node, ast.FunctionDef) and node.name == entry), None)
    except InputError:
        return []
    if body is None:
        return []
    found, inside = [], set()
    for node in ast.walk(body):
        for kind, first, calls in _taken_away(node):
            found.append((first, kind))
            inside.update(calls)
    found += [(node, STEPS[_name(node).split(".")[-1]]) for node in _calls(body) if node not in inside]
    lines, ends = code.splitlines(), {}
    for node in ast.walk(body):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.Return, ast.Expr)):
            on_it = [step for step, _ in found if node.lineno <= step.lineno <= node.end_lineno]
            if len(on_it) == 1:
                ends[on_it[0]] = _comment(lines[node.end_lineno - 1], node.end_col_offset)
    out, seen = [], {}
    for node, kind in sorted(found, key=lambda step: (step[0].lineno, step[0].col_offset)):
        seen[kind] = seen.get(kind, 0) + 1
        out.append({"id": f"{kind}_{seen[kind]}", "name": ends.get(node) or kind.capitalize(), "type": kind, "line": node.lineno})
    return out


def _calls(tree) -> list[ast.Call]:
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call) and _name(node).split(".")[-1] in STEPS]


def _taken_away(node) -> list[tuple]:
    """What the names of the calls do not say: round material taken away is a hole, whatever places it,
    and the body added to itself in a list is a pattern. (kind, the call it is at, the calls it is made of)."""
    taken = node.value if isinstance(node, ast.AugAssign) else node.right if isinstance(node, ast.BinOp) else None
    if taken is None:
        return []
    calls = _calls(taken)
    kinds = {STEPS[_name(call).split(".")[-1]] for call in calls}
    if isinstance(node.op, ast.Sub) and "cylinder" in kinds and kinds <= {"cylinder", "cone", "pattern"}:
        return [("hole", min(calls, key=lambda call: (call.lineno, call.col_offset)), calls)]
    if isinstance(node, ast.AugAssign) and isinstance(taken, ast.ListComp) and not calls:
        return [("pattern", taken, [])]
    return []


def set_dimension(code: str, name, value, entry: str | None = None) -> tuple[str, str]:
    """The script with one number in it changed, and the words for the history."""
    if not is_number(value):
        raise InputError(f"value must be a number, not {value!r}")
    sizes = _sizes(code, entry)
    if name not in sizes:
        raise InputError(f"the script has no size called {name!r}",
                         hint=f"Its sizes are {', '.join(sizes)}." if sizes else
                         "It has no line such as WIDTH = 40 at the top. Send the whole script with code.")
    node, old = sizes[name], _number(sizes[name])
    if isinstance(old, int) and value == int(value):
        value = int(value)
    lines = code.splitlines(True)
    line = lines[node.lineno - 1].encode()          # the syntax tree counts columns in bytes
    lines[node.lineno - 1] = (line[:node.col_offset] + repr(value).encode() + line[node.end_col_offset:]).decode()
    return "".join(lines), f"Changed {name.replace('_', ' ').lower()} from {old:g} to {value:g}"
