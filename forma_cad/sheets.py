"""Sheets and their pictures. A sheet is drawn in the worker: a Python of its own took four seconds to start."""
from __future__ import annotations

import hashlib
import importlib
import io
import json
import math
import os
import shutil
import sys
import tempfile
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout

from . import events, kernel, sheet_picture, worker
from .contract import measure_shape
from .errors import InputError, NotFound, OpError
from .paths import GARY_ROOT

bodies, geometry = map(kernel.Late, ("bodies", "geometry"))

DRAW_S = 600         # a large assembly takes minutes
SLOW_S = 0.7         # drawing that takes longer than this is reported as progress
MOST_FACES = 1500    # more than this is a mesh, and hidden lines take many minutes
MOST_SHEETS = 40
MOST_LINES = 8       # of the parts of a set on its first sheet
REVISION, NAME = 8, 60                  # letters that fit in the title block
_one_at_a_time: dict[str, threading.Lock] = defaultdict(threading.Lock)      # by the file they write, or the project
_how: bytes | None = None               # the code that makes the views


def draw(output: str, arguments: list[str]) -> None:
    """The drawing package with the arguments of its command line. Raises InputError with what it refuses."""
    with _one_at_a_time[output]:
        _drawn([f"--output={output}", *arguments])


def of_document(document, folder: str, stem: str, *, chosen: str, each: bool, section: str, title: str, revision: str, by: str,
                more: list[str]) -> dict:
    """Draw bodies of a document: `chosen` are their ids with commas between them, or `shown`. One body stands on its sheet by
    itself; several stand where the project has them. With `each`, a sheet for every different part follows in the same PDF."""
    for what, text, room in (("revision", revision, REVISION), ("name of who drew it", by, NAME)):
        if len(text) > room:
            raise InputError(f"the {what} has {len(text)} letters, and the title block has room for {room}")
    document.refresh()
    with document.lock:
        now = json.loads(json.dumps(document.bodies))
    known = {body["id"]: body for body in now}
    unknown = [name for name in chosen.split(",") if name not in known]
    if chosen != "shown" and unknown:
        raise InputError(f"there is no body {unknown[0]!r}", hint=f"The bodies are: {', '.join(known) or 'none'}.")
    taken = [body for body in now if (body["visible"] and not body.get("hole") if chosen == "shown" else body["id"] in chosen.split(","))]
    if not taken:
        raise NotFound("there is nothing to draw", hint="Add a body, or show one that is hidden.")
    parts: dict[str, list[dict]] = defaultdict(list)            # the same part twice gets one sheet
    for body in now:
        parts[_what(body)].append(body)
    numbers = {what: i for i, what in enumerate(parts, 1)}
    wanted = [(title or (taken[0]["name"] if len(taken) == 1 else document.name), taken, "", 1)]
    if each and len(taken) > 1:
        singles = [[body for body in same if body in taken] for same in parts.values()]
        wanted += [(same[0]["name"], same[:1], f"-{numbers[_what(same[0])]}", len(same)) for same in singles if same]
    elif len(taken) == 1 and len(parts) > 1:
        wanted[0] = (wanted[0][0], taken, f"-{numbers[_what(taken[0])]}", 1)
    if len(wanted) > MOST_SHEETS:
        raise InputError(f"that is {len(wanted)} sheets, and one file takes {MOST_SHEETS}", hint="Choose fewer bodies.")
    jobs, looks, drawn, cut = [], [], [], None
    views = next((word.partition("=")[2] for word in more if word.startswith("--views=")), "").split(",")
    # One drawing at a time for a project: the next one finds the views of the last.
    with _one_at_a_time[document.folder], tempfile.TemporaryDirectory(prefix="garycad-sheets-") as made, \
            events.progress("drawing", "Drawing the sheet", after=SLOW_S) as say:
        for i, (name, group, number, pieces) in enumerate(wanted, 1):
            shape, own = _standing(document, group)
            if bodies.count(shape) > MOST_FACES:
                raise InputError(f"{name} has {bodies.count(shape)} faces, too many for a drawing", hint="Hide it, or choose the bodies to draw.")
            measured = measure_shape(shape)
            step, output = os.path.join(made, f"{i}.step"), os.path.join(made, f"{i}.dxf")
            geometry.write_shape(shape, step)
            words = {"title": name, "dwg-number": f"DWG-3D3D-{document.name.upper()}{number}", "revision": revision, "by": by,
                     "page": f"{i}/{len(wanted)}" if len(wanted) > 1 else ""}
            if section and i == 1:
                cut = _section(section, measured)
                words["section"] = f"{cut['axis']}={cut['at']!r}"
            notes = _contents(wanted[1:]) if i == 1 else [f"{pieces} PIECES OF THIS PART."] if pieces > 1 else []
            keep = document.path(".build", _views_of(group, own))
            if marked := _marked(group, own):
                words["marks"] = os.path.join(made, f"{i}.json")
                with open(words["marks"], "w", encoding="utf-8") as f:
                    json.dump(marked, f)
            looks += [{"step": step, "keep": keep, "view": view, "at": None} for view in views]
            if "section" in words:
                looks.append({"step": step, "keep": keep, "view": cut["axis"], "at": cut["at"]})
            jobs.append([f"--output={output}", step, "--pdf", f"--keep={keep}", *more, *(f"--{key}={value}" for key, value in words.items() if value),
                         *(f"--note={note}" for note in notes)])
            drawn.append({"title": name, "bodies": [body["id"] for body in group], "pieces": len(group) if i == 1 else pieces, "measured": measured})
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as side_by_side:
            list(side_by_side.map(_look_ahead, looks))
            for i, _ in enumerate(side_by_side.map(_drawn, jobs), 1):
                if i < len(jobs):
                    say(f"Sheet {i + 1} of {len(jobs)}, {wanted[i][0]}")
        if len(jobs) > 1:
            from forma_mcp.pdf import bound
            pages = [sheet_picture.page(os.path.join(made, f"{i}.pdf")) for i in range(1, len(jobs) + 1)]
            with open(os.path.join(made, "1.pdf"), "wb") as f:
                f.write(bound(pages))
        for kind in ("dxf", "pdf"):                 # whole at once: someone may be reading the last one
            waiting = os.path.join(folder, f"{stem}.{kind}.{threading.get_ident()}")
            shutil.copyfile(os.path.join(made, f"1.{kind}"), waiting)
            os.replace(waiting, os.path.join(folder, f"{stem}.{kind}"))
    return {"sheets": drawn, "section": cut, "measured": drawn[0]["measured"]}


def _contents(parts: list[tuple]) -> list[str]:
    """What the first sheet of a set says about the others."""
    if len(parts) > MOST_LINES:
        return [f"{len(parts)} DIFFERENT PARTS, EACH WITH ITS SIZES ON SHEETS 2 TO {len(parts) + 1}."]
    return [f"SHEET {i}: {name}{f', {pieces} PIECES' if pieces > 1 else ''}" for i, (name, _, _, pieces) in enumerate(parts, 2)]


def _what(body: dict) -> str:
    """What a body is made of, without its name, colour and place: two with the same are the same part."""
    steps = [{key: value for key, value in feature.items() if key not in ("id", "name")} for feature in body.get("features") or []]
    return json.dumps([body["kind"], steps, body.get("rollback") and len(steps), body.get("code"), body.get("entry"), body.get("hash")], sort_keys=True)


def _standing(document, group: list[dict]) -> tuple:
    """(the shape to draw, whether it is in its own frame): one body that leans in the project, and is straight in that."""
    from .net import Net
    scanned = next((body["name"] for body in group if isinstance(document.shape(body), Net)), None)
    if scanned:
        raise InputError(f"{scanned} is a scanned shape, and a drawing needs true edges", hint="Turn it into a CAD part first, or draw the other bodies.")
    if len(group) > 1:
        return bodies.together([bodies.place(document.shape(body), body["transform"]) for body in group]), False
    own = document.shape(group[0])
    placed = bodies.place(own, group[0]["transform"])
    room, own_room = (math.prod(measure_shape(shape)["size"]) for shape in (placed, own))
    return (own, True) if own_room < 0.995 * room else (placed, False)


def _marked(group: list[dict], own: bool) -> list[dict]:
    """The notes that stand on these bodies, where the sheet has them."""
    from .document import STILL, _carried
    return [note for body in group for note in (body.get("notes") or [] if own else _carried(body.get("notes"), body["transform"], STILL))]


def _views_of(group: list[dict], own: bool) -> str:
    """The folder for the views of this shape, as this version of GaryCAD draws them. A body's rev never belongs to another shape."""
    global _how
    if _how is None:
        package = os.path.join(GARY_ROOT, "overlay", "blueprint", "scripts", "blueprint")
        _how = b"".join(open(os.path.join(package, f"{name}.py"), "rb").read() for name in ("projection", "section", "kept"))
    what = json.dumps([[body["id"], body["rev"], None if own else body["transform"]] for body in group]).encode()
    return f"views-{hashlib.sha256(_how + what).hexdigest()[:24]}"


def _look_ahead(look: dict) -> None:
    """Make one view and keep it. What goes wrong here goes wrong again when the sheet is drawn, and is told then."""
    if not os.path.exists(os.path.join(look["keep"], f"{look['view']}.view" if look["at"] is None else f"section-{look['view']}-{look['at']!r}.view")):
        try:
            worker.call("forma_cad.sheets:_look", look, DRAW_S)
        except OpError:
            pass


def _look(step: str, keep: str, view: str, at: float | None) -> None:
    kept, projection = _package("kept"), _package("projection")
    model = projection.load_step(step)
    kept.view(keep, model, view) if at is None else kept.cut(keep, model, view, at)


def _drawn(arguments: list[str]) -> None:
    worker.call("forma_cad.sheets:_draw", {"arguments": arguments}, DRAW_S)


def _section(text: str, measured: dict) -> dict:
    """Where a section goes: `x`, `y` or `z` for the middle of the part, or a place such as `x=10`."""
    axis, given, at = text.strip().lower().partition("=")
    if axis not in ("x", "y", "z"):
        raise InputError(f"a section is given as x, y or z, or with a place in mm such as z=10, not {text!r}")
    low, high = (measured[side]["xyz".index(axis)] for side in ("bbox_min", "bbox_max"))
    try:
        place = float(at) if given else round((low + high) / 2, 4)
    except ValueError:
        raise InputError(f"a section needs a place in mm such as {axis}=10, not {text!r}") from None
    if not low < place < high:
        raise InputError(f"the section {axis}={place:g} misses the part", hint=f"It goes from {low:g} to {high:g} mm.")
    return {"axis": axis, "at": place, "from": low, "to": high}


def picture(pdf: str) -> bytes:
    """The picture of a sheet as a PNG, painted when there is none yet or the sheet was drawn again. It carries the
    time of the sheet it shows, for the sheet can be drawn again while it is being painted."""
    path, drawn = f"{pdf[:-4]}_preview.png", os.stat(pdf).st_mtime_ns
    if not os.path.exists(path) or os.stat(path).st_mtime_ns != drawn:
        waiting = f"{path}.{threading.get_ident()}"
        sheet_picture.draw(pdf, waiting)
        os.utime(waiting, ns=(drawn, drawn))
        os.replace(waiting, path)
    with open(path, "rb") as f:
        return f.read()


def _package(name: str):
    folder = os.path.join(GARY_ROOT, "overlay", "blueprint", "scripts")
    if folder not in sys.path:
        sys.path.append(folder)
    return importlib.import_module(f"blueprint.{name}")


def _draw(arguments: list[str]) -> None:
    main, said = _package("__main__").main, io.StringIO()
    try:
        with redirect_stdout(said), redirect_stderr(said):
            main(arguments)
    except SystemExit as stop:
        if stop.code:
            raise InputError(said.getvalue().strip().partition("blueprint: error: ")[2] or "the sheet could not be drawn") from None
