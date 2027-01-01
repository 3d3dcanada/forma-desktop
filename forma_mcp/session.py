"""A modelling session: names stay between runs, so a part is built one step at a time.

The live names are in memory. What is kept on disk is the list of accepted steps, so after a
restart, a crash or a jump to an older version the session is played again from its steps. A step
that fails or is refused leaves no trace, also when it changed an object in place.

Runs in the warm CAD process.
"""
from __future__ import annotations

import ast
import builtins
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
import re as _re
import sys

from .explain import code_error

_live: dict[str, tuple[str, dict]] = {}     # project -> (key of its steps, names)


def _key(steps: list[str]) -> str:
    return hashlib.sha256(json.dumps(steps).encode()).hexdigest()


def _fresh() -> dict:
    names: dict = {"__name__": "forma_part", "__builtins__": builtins}
    exec("from build123d import *\nimport math", names)   # noqa: S102 - what every part starts with
    names["__given__"] = frozenset(names)
    return names


def _execute(code: str, names: dict, folder: str) -> str:
    """Run one step inside the limits. Returns what it printed."""
    return _execute_with(lambda: exec(compile(code, "<step>", "exec"), names), code, folder, names)   # noqa: S102 - this is the tool


def _execute_with(work, code: str, folder: str, names=()) -> str:
    from .limits import guard
    printed, here, path = io.StringIO(), os.getcwd(), list(sys.path)
    os.makedirs(folder, exist_ok=True)
    try:
        os.chdir(folder)
        sys.path.insert(0, folder)
        with redirect_stdout(printed), redirect_stderr(printed), guard():
            work()
    except (Exception, SystemExit) as error:  # noqa: BLE001 - agent code may raise anything
        raise code_error(error, code, "<step>", names) from None
    finally:
        os.chdir(here)
        sys.path[:] = path
        from .kernel import _forget_modules
        _forget_modules(folder)
    return printed.getvalue()


def inside(function, folder: str, code: str):
    """Call something the step defined, under the same limits."""
    result = []
    _execute_with(lambda: result.append(function()), code, folder)
    return result[0]


def names_for(project: str, steps: list[str], folder: str) -> dict:
    """The names those steps leave, from memory or played again."""
    key, names = _live.get(project, (None, None))
    if key != _key(steps):
        names = _fresh()
        for step in steps:
            _execute(step, names, folder)
        _live[project] = (_key(steps), names)
    return _live[project][1]


def step(project: str, steps: list[str], code: str, folder: str) -> tuple[dict, str]:
    """Run one more step on a copy of the names. Nothing counts until keep() is called; until then
    the session is as it was before."""
    before = names_for(project, steps, folder)
    undo = _remember(before)
    names = dict(before)
    del _live[project]
    try:
        printed = _execute(code, names, folder)
    except Exception:
        if undo is not None:            # otherwise the next run plays the steps again
            undo()
            _live[project] = (_key(steps), before)
        raise
    names[_UNDO] = undo and (lambda: (undo(), _live.update({project: (_key(steps), before)})))
    return names, printed


_UNDO = "__undo__"


def keep(project: str, steps: list[str], names: dict):
    names.pop(_UNDO, None)
    _live[project] = (_key(steps), names)


def refuse(names: dict):
    """The step ran but its result is not wanted: put back what it changed in place."""
    undo = names.pop(_UNDO, None)
    if undo is not None:
        undo()


def _remember(names: dict):
    """A function that puts every object in `names` back as it is now, or None when one of them can
    change in ways that cannot be put back (a builder, an open file)."""
    from build123d import Axis, Color, Location, Plane, Shape, Vector
    fixed = (int, float, complex, str, bytes, bool, range, frozenset, type(None), type, type(json), Vector, Location, Plane, Axis, Color)
    actions = []

    def note(value, depth=0) -> bool:
        if isinstance(value, fixed) or callable(value) and not isinstance(value, Shape):
            return True
        if isinstance(value, Shape):
            raw = value.wrapped
            place = raw.Location() if raw is not None else None

            def back():
                value.wrapped = raw
                if raw is not None:
                    raw.Location(place)
            actions.append(back)
            return True
        if depth < 3 and isinstance(value, (list, dict, set, tuple)):
            inside = list(value.values()) if isinstance(value, dict) else list(value)
            if not isinstance(value, tuple):
                saved = value.copy()

                def refill():
                    value.clear()
                    (value.extend if isinstance(value, list) else value.update)(saved)
                actions.append(refill)
            return all(note(item, depth + 1) for item in inside)
        return False

    given = names["__given__"]
    if not all(note(value) for name, value in names.items() if name not in given and name != "__given__"):
        return None
    return lambda: [action() for action in actions]


# ------------------------------------------------------------------------------ results
def made(code: str, names: dict) -> list[str]:
    """Names this step assigned at the top level that hold a shape, in order."""
    found = []
    for name in _bound(ast.parse(code)):
        if name in names and is_part(names[name]) and name not in found:
            found.append(name)
    return found


def is_part(value) -> bool:
    from build123d import BuildPart, Compound, Part, Solid
    if isinstance(value, BuildPart):
        return True
    return isinstance(value, (Part, Solid, Compound)) and value.wrapped is not None and bool(value.solids())


def _bound(tree) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            found.append(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            found.append(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            found += [(a.asname or a.name).split(".")[0] for a in node.names]
    return found


# ------------------------------------------------------------------------------ the script
def bound(code: str) -> set[str]:
    """The names a step sets."""
    return set(_bound(ast.parse(code)))


def prune(steps: list[str], wanted: set[str]) -> list[str]:
    """The steps that `wanted` still needs. An agent often sends a whole part again; what the new
    one replaced would only slow down every replay and clutter the script."""
    needed, kept, imports = set(wanted), [], []
    for code in reversed(steps):
        tree = ast.parse(code)
        reads = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        reads |= {n.target.id for n in ast.walk(tree) if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name)}
        bound = set(_bound(tree))
        acts = any(isinstance(n, (ast.With, ast.Delete)) or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call))
                   or (isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.ctx, (ast.Store, ast.Del)))
                   for n in ast.walk(tree))
        if not (bound & needed or (acts and reads & needed)):
            imports += [ast.unparse(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            continue
        kept.append(code)
        sure, before = set(), set()     # what certainly gets a new value here, and what is read ahead of that
        for node in tree.body:
            before |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} - sure
            before |= {n.target.id for n in ast.walk(node) if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name)} - sure
            if isinstance(node, ast.Assign):
                sure |= {t.id for t in node.targets if isinstance(t, ast.Name)}
            elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                sure.add(node.name)
        needed = (needed - sure) | before
    kept.reverse()
    if imports:
        kept.insert(0, "\n".join(dict.fromkeys(reversed(imports))))
    return kept


def script(steps: list[str], entries: list[str], title: str) -> str:
    """The part as one file that runs without GaryCAD: its named sizes at the top, then gen_step() with
    the steps in order. `as_step` is the way back."""
    code = "\n\n".join(text.strip("\n") for text in prune(steps, set(entries)))
    tree, lines = ast.parse(code), code.splitlines()
    bound = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
    read = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    starts = [line for node in tree.body for line in range(node.lineno, node.end_lineno + 1)]
    imports, sizes = [], {}
    # A size that every step gives the same value stands at the top once.
    given = {}
    for node in tree.body:
        if _size(node):
            given.setdefault(node.targets[0].id, []).append(ast.unparse(node.value))
    alike = {name for name, values in given.items() if len(values) == bound.count(name) and len(set(values)) == 1}
    for node in tree.body:
        own = range(node.lineno - 1, node.end_lineno)
        if any(starts.count(line + 1) > 1 for line in own):
            continue                    # two statements on one line stay where they are
        text = "\n".join(lines[line] for line in own)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if text not in imports and text != "from build123d import *":
                imports.append(text)
        elif _size(node) and node.targets[0].id in alike:
            name = node.targets[0].id
            if name in read and ("#" in text or name not in sizes):
                sizes[name] = text
        else:
            continue
        for line in own:
            lines[line] = None
    if "math" in read and "import math" not in imports:
        imports.insert(0, "import math")
    if "import math" in imports and "math" not in read:
        imports.remove("import math")
    result = entries[0] if len(entries) == 1 else f"Compound(children=[{', '.join(entries)}])"
    head = [f'"""{title}. Made with GaryCAD."""', "from build123d import *", *imports, *(["", *sizes.values()] if sizes else [])]
    body = _laid_out(lines, _text_lines(code), "    ")
    return "\n".join([*head, "", "", "def gen_step():", *body, f"    return {result}", ""])


def _size(node) -> bool:
    """`NAME = 12.5`, the kind of line a person can change in the studio."""
    if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return False
    value = node.value.operand if isinstance(node.value, ast.UnaryOp) and isinstance(node.value.op, ast.USub) else node.value
    return isinstance(value, ast.Constant) and type(value.value) in (int, float)


def _text_lines(code: str) -> set[int]:
    """Lines (from 0) that begin inside a text of several lines. Their spaces are part of the text."""
    return {line for node in ast.walk(ast.parse(code)) if isinstance(node, (ast.Constant, ast.JoinedStr))
            and node.end_lineno > node.lineno and not (isinstance(node, ast.Constant) and not isinstance(node.value, (str, bytes)))
            for line in range(node.lineno, node.end_lineno)}


def _laid_out(lines: list, fixed: set[int], indent: str = "") -> list[str]:
    """Indented, with no empty line at either end and never two in a row, except inside a text."""
    out = []
    for number, line in enumerate(lines):
        if line is None:
            continue
        if number in fixed:
            out.append(line)
        elif line.strip():
            out.append(indent + line)
        elif out and out[-1].strip():
            out.append("")
    while out and not out[-1].strip():
        out.pop()
    return out


def tidy(code: str) -> str:
    return "\n".join(_laid_out(code.splitlines(), _text_lines(code)))


def as_step(code: str, name: str, entry: str = "gen_step") -> str:
    """A whole script as one step of a session, leaving its part in the variable `name`. Lines keep
    their numbers, so an error still points at the right one."""
    tree, lines = ast.parse(code), code.splitlines()
    function = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == entry), None)
    if function is None:
        return code
    for node in tree.body:
        text = "\n".join(lines[node.lineno - 1:node.end_lineno]).strip()
        if text in ("from build123d import *", "import math") or node is tree.body[0] and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            lines[node.lineno - 1:node.end_lineno] = [""] * (node.end_lineno - node.lineno + 1)
    first = min([function.lineno, *(d.lineno for d in function.decorator_list)]) - 1
    returns = [n for n in ast.walk(function) if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom, ast.Global, ast.Nonlocal))]
    inner = {id(r) for n in ast.walk(function) if n is not function and isinstance(n, (ast.FunctionDef, ast.Lambda, ast.AsyncFunctionDef))
             for r in ast.walk(n) if isinstance(r, (ast.Return, ast.Yield, ast.YieldFrom))}
    returns = [r for r in returns if id(r) not in inner]
    last = function.body[-1]
    plain = (returns == [last] and isinstance(last, ast.Return) and last.value is not None and not function.decorator_list
             and not ast.unparse(function.args) and function.body[0].lineno > function.lineno)
    if not plain:
        made = f"make_{name}"
        for number in range(first, function.end_lineno):
            lines[number] = _re.sub(rf"\b{entry}\b", made, lines[number])
        return "\n".join(lines).rstrip() + f"\n{name} = {made}()\n"
    # The body of the function becomes the step itself, so its lines can be added to one by one.
    depth, fixed = function.body[0].col_offset, _text_lines(code)
    for number in range(function.lineno - 1, function.end_lineno):
        if number < function.body[0].lineno - 1 and not lines[number].lstrip().startswith("#"):
            lines[number] = ""
        elif number not in fixed:
            lines[number] = lines[number][depth:] if not lines[number][:depth].strip() else lines[number].lstrip()
    given = "\n".join([lines[last.lineno - 1][len("return"):].strip(), *lines[last.lineno:last.end_lineno]])
    lines[last.lineno - 1:last.end_lineno] = [] if given.strip() == name else [f"{name} = {given}"]
    return "\n".join(lines).rstrip() + "\n"


def apart(code: str, name: str, taken: set[str]) -> str:
    """The step with names of its own where it would set one that another part still uses: a copy of a part made by code
    calls everything as the first one does. `long` of the part `lid` becomes `lid_long`."""
    tree = ast.parse(code)
    brought = {(a.asname or a.name).split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    clash = {one: f"{name}_{one}" for one in _bound(tree) if one in taken and one != name and one not in brought}
    if not clash:
        return code
    lines, spots = [line.encode() for line in code.splitlines()], []

    def visit(node, hidden):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in clash and node.name not in hidden:
            spots.append((node.lineno, lines[node.lineno - 1].index(node.name.encode(), node.col_offset + 3), node.name))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for part in [*node.args.defaults, *filter(None, node.args.kw_defaults), *getattr(node, "decorator_list", ())]:
                visit(part, hidden)
            # A name that the function sets itself, or takes, is another one.
            own = {part.arg for part in ast.walk(node.args) if isinstance(part, ast.arg)}
            inner = [node.body] if isinstance(node, ast.Lambda) else node.body
            shared = {one for part in inner for deep in ast.walk(part) if isinstance(deep, ast.Global) for one in deep.names}
            own |= {deep.id for part in inner for deep in ast.walk(part) if isinstance(deep, ast.Name) and isinstance(deep.ctx, ast.Store)} - shared
            for part in inner:
                visit(part, hidden | own)
            return
        if isinstance(node, ast.ClassDef):          # what a class holds is asked for by name, `part.long`, and its functions do not see it
            made = {part.name for part in node.body if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef))}
            own = made.union(*(_bound(part) for part in node.body if not isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef))))
            for part in node.body:
                visit(part, hidden | ({part.name} if getattr(part, "name", None) in made else own))
            for part in (*node.bases, *node.keywords, *node.decorator_list):
                visit(part, hidden)
            return
        if isinstance(node, ast.Name) and node.id in clash and node.id not in hidden:
            spots.append((node.lineno, node.col_offset, node.id))
        if isinstance(node, ast.Global):
            spots.extend((node.lineno, match.start(), one) for one in node.names if one in clash
                         for match in _re.finditer(rb"\b%s\b" % one.encode(), lines[node.lineno - 1]))
        for part in ast.iter_child_nodes(node):
            visit(part, hidden)

    visit(tree, frozenset())
    for node in tree.body:          # a size keeps the words it has in the studio
        if _size(node) and node.targets[0].id in clash and b"#" not in lines[node.end_lineno - 1]:
            lines[node.end_lineno - 1] += f"  # {node.targets[0].id.replace('_', ' ').strip().capitalize()}".encode()
    for row, column, one in sorted(set(spots), reverse=True):
        line = lines[row - 1]
        lines[row - 1] = line[:column] + clash[one].encode() + line[column + len(one.encode()):]
    return b"\n".join(lines).decode() + "\n"


def one_per_line(code: str) -> str:
    """`L, W = 80, 50` as two lines, so that each size can be found and changed by itself."""
    lines = code.splitlines()
    for node in reversed(ast.parse(code).body):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and node.lineno == node.end_lineno
                and isinstance(node.targets[0], ast.Tuple) and isinstance(node.value, ast.Tuple)
                and len(node.targets[0].elts) == len(node.value.elts)):
            continue
        whole = lines[node.lineno - 1]
        after = whole.encode()[node.end_col_offset:].decode().strip()
        single = [ast.Assign([t], v) for t, v in zip(node.targets[0].elts, node.value.elts)]
        if node.col_offset or (after and not after.startswith("#")) or not all(map(_size, single)):
            continue
        lines[node.lineno - 1:node.lineno] = ([after] if after else []) + [ast.unparse(ast.fix_missing_locations(n)) for n in single]
    return "\n".join(lines) + ("\n" if code.endswith("\n") else "")


def hold(code: str, hand: dict) -> tuple[str, dict, list[str]]:
    """The code with the sizes a person set by hand still in it. Code that repeats the number from
    before is only out of date; code with a third number means it. Returns (code, sizes still held, notes)."""
    from forma_cad import scripts
    if any(isinstance(n, ast.Tuple) and any(isinstance(e, ast.Name) and e.id in hand for e in n.elts) for n in ast.walk(ast.parse(code))):
        code = one_per_line(code)
    given, held, notes = {d["name"]: d["value"] for d in scripts.dimensions(code)}, dict(hand), []
    for name, size in hand.items():
        if name not in given or given[name] == size["now"]:
            continue
        if given[name] == size["was"]:
            code = scripts.set_dimension(code, name, size["now"])[0]
            notes.append(f"kept {name} = {size['now']:g}, which a person set by hand; your code still said {size['was']:g}. "
                         f"To change it, use gary_edit script.set")
        else:
            del held[name]
            notes.append(f"{name} was {size['now']:g}, set by a person, and is now {given[name]:g}")
    return code, held, notes


def checked(code: str):
    """The code parses, or an error that points at the line."""
    if not isinstance(code, str) or not code.strip():
        return
    try:
        ast.parse(code)
    except SyntaxError as error:
        raise code_error(error, code, "<step>") from None
