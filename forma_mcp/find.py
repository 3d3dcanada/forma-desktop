"""What GaryCAD can build with, found by words: shapes, tools, hardware, mechanisms, parts and data.

A search answers with names only. Details come when one name is asked for, because the whole
catalogue is far more than an agent wants to read.

Runs in the warm CAD process.
"""
from __future__ import annotations

import ast
from functools import lru_cache
import json
import os
import re

from forma_cad.errors import InputError
from forma_cad.paths import GARY_ROOT, library_parts

DOMAINS = os.path.join(GARY_ROOT, "domains")
MARINE = os.path.join(DOMAINS, "marine")
PAGE = 20
_HARDWARE = ("socket head cap screw", "countersunk screw", "pan head screw", "hex head bolt", "hex nut", "plain washer",
             "ball bearing", "iso thread")
_MECHANISMS = {
    "threads": ("thread", "threaded"),
    "involute": ("spur_gear",),
    "gears": ("helical_gear", "herringbone_gear", "crown_gear", "pin_drum"),
    "fittings": ("capped_pad", "flatted_rod", "pad_stem", "d_bore", "retaining_pin", "snap_spigot", "snap_socket", "face_key"),
    "patterns": ("hex_lattice", "web", "voronoi", "swept_slots", "wall_slots"),
}
def _mechanisms() -> dict:
    """GaryCAD works without the domains folder."""
    return _MECHANISMS if os.path.isdir(os.path.join(DOMAINS, "mechanisms")) else {}


_OPS = {
    "feature.add": {"what": "Add a shape or a tool to a body.",
                    "args": {"type": "a shape or tool name", "params": "its sizes in mm", "mode": "add, cut or intersect (shapes only)",
                             "transform": {"pos": [0, 0, 0], "rot": {"axis": [0, 0, 1], "angle_deg": 0}},
                             "target": "for tools: a face or edge id from gary_look, such as \"f7\" or [\"e3\", \"e4\"]"},
                    "example": {"op": "feature.add", "args": {"type": "fillet", "params": {"size": 2}, "target": ["e3", "e4"]}}},
    "feature.update": {"what": "Change an edit you made.", "args": {"id": "such as fillet_001", "params": "only what changes", "transform": "", "mode": "", "name": ""}},
    "feature.delete": {"what": "Take an edit away.", "args": {"id": "such as fillet_001"}},
    "script.set": {"what": "Set a named size of a part made by code.", "args": {"dimension": "a name from the top of its script, such as wall", "value": 3}},
    "body.add": {"what": "A new body: one shape, or everything in a STEP, STL or GLB file.",
                 "args": {"name": "", "feature": {"type": "box", "params": {"size": [40, 20, 5]}}, "file": "instead of feature: the full path"}},
    "body.update": {"what": "Rename, colour, hide or place a body.",
                    "args": {"name": "", "color": "#3B82F6", "visible": True, "transform": {"pos": [0, 0, 30], "rot": {"axis": [0, 0, 1], "angle_deg": 90}}}},
    "body.combine": {"what": "Join, cut or intersect a body with others.", "args": {"with": ["b2"], "mode": "add, cut or intersect", "keep": "true keeps the others"}},
    "body.split": {"what": "Cut a body into pieces, such as for a small printer, with loose pins that line them up.",
                   "args": {"normal": "the way through the cuts, such as [1, 0, 0]", "pieces": "equal ones, 2 to 20", "at": "instead of pieces: places of the cuts in mm along normal, such as [-20, 35]",
                            "pins": {"diameter": 4, "gap": 0.2}}},
    "body.delete": {"what": "Remove a body.", "args": {}},
    "steps": {"what": "Several changes to one body as one undo step, said by face and place: on drawn parts, CAD files and 3D models of triangles.",
              "args": {"steps": "a list of changes; how is under `more`"},
              "example": {"op": "steps", "args": {"steps": [{"do": "add", "type": "hole", "params": {"diameter": 5}, "on": ["f3"], "at": [10, 0, 5]}, {"do": "change", "step": "fillet_002", "params": {"size": 3}}]}}},
}


@lru_cache(maxsize=1)
def index() -> list[tuple[str, str]]:
    """(name, what it is) for everything, in a fixed order."""
    from forma_cad.catalogue import MODIFIER_PARAMS, PRIMITIVE_PARAMS
    rows = [(f"op:{name}", row["what"]) for name, row in _OPS.items()]
    rows += [(f"tool:{name}", f"changes a body: {', '.join(p.name for p in params if p.name != 'target')}")
             for name, params in sorted(MODIFIER_PARAMS.items())]
    rows += [(f"shape:{name}", ", ".join(p.name for p in params if p.name != "center")[:90])
             for name, params in sorted(PRIMITIVE_PARAMS.items())]
    rows += [(f"hardware:{name}", "exact size from the ISO table; add the size, such as M6x20") for name in _HARDWARE]
    rows += [(f"mechanism:{module}.{name}", (_function(module, name)[1] or "").split("\n")[0][:110])
             for module, names in _mechanisms().items() for name in names]
    rows += [(f"data:{key}", what) for key, (what, _) in _data().items()]
    rows += [(f"part:{p['id']}", f"{p['name']} ({p['category']}, {p.get('family', '')})" + (", simplified" if p.get("simplified") else "")) for p in _parts().values()]
    return rows


@lru_cache(maxsize=1)
def _parts() -> dict:
    return {p["id"]: p for p in library_parts()}


@lru_cache(maxsize=1)
def _data() -> dict:
    """Tables of the marine reference data: key -> (what, value)."""
    place, out = os.path.join(MARINE, "data"), {}
    for file in sorted(os.listdir(place)) if os.path.isdir(place) else ():
        with open(os.path.join(place, file), encoding="utf-8") as stream:
            table = json.load(stream)
        topic = file.removesuffix(".json")
        for group, value in table.items():
            if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
                for i, row in enumerate(value):
                    first = next((str(row[k]) for k in ("name", "size", "thread", "designation", "dash") if row.get(k)), None) \
                        or next((str(v) for v in row.values() if isinstance(v, (str, int, float))), str(i))
                    key = f"{topic}/{group}/{first}"
                    out[key if key not in out else f"{key}-{i}"] = (_words(row), row)
            elif isinstance(value, dict) and all(isinstance(v, dict) for v in value.values()):
                for name, row in value.items():
                    out[f"{topic}/{group}/{name}"] = (_words(row), row)
            elif not isinstance(value, (str, int, float)):
                out[f"{topic}/{group}"] = (_words(value), value)
    return out


def _words(row) -> str:
    text = json.dumps(row, ensure_ascii=False).replace('"', "").strip("{}[]")
    return text if len(text) <= 90 else text[:87] + "..."


def _function(module: str, name: str):
    """Signature and docstring, read from the source, so searching imports nothing."""
    tree = _source(module)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return f"{name}({ast.unparse(node.args)})", ast.get_docstring(node)
    return name, ""


@lru_cache(maxsize=8)
def _source(module: str):
    with open(os.path.join(DOMAINS, "mechanisms", module + ".py"), encoding="utf-8") as stream:
        return ast.parse(stream.read())


# ------------------------------------------------------------------------------ the tool
def find(query: str = "", name: str = "", page: int = 1):
    if name:
        return details(name), []
    if not query.strip():
        counts: dict[str, int] = {}
        for key, _ in index():
            counts[key.split(":")[0]] = counts.get(key.split(":")[0], 0) + 1
        return {"kinds": counts, "examples": ["fillet", "M6 socket head cap screw 20 long", "608 bearing", "cable gland m20", "o-ring", "PETG", "snap"],
                "hint": "Search with query, then ask for one with name to get its details."}, []
    terms = [t for t in re.split(r"[^a-z0-9.]+", query.lower()) if t]
    ranked = []
    hardware = _hardware(query)
    for i, (key, what) in enumerate(index()):
        text, short = f"{key} {what}".lower(), key.lower()
        score = sum(3 if re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", short) else 2 if t in short else 1 if t in text else 0 for t in terms)
        hits = sum(t in text for t in terms)
        if hits and (hits == len(terms) or hits >= len(terms) * 0.6):
            ranked.append((-hits, -score, i, key, what))
    ranked.sort()
    rows = [{"name": key, "what": what} for *_, key, what in ranked]
    if hardware and hardware["ok"]:
        rows.insert(0, {"name": f"hardware:{query.strip()}", "what": f"{hardware['kind']} {hardware.get('size', '')}" + ("" if " for a screw" in hardware["kind"] else ", ready to place")})
    if not rows:
        return {"found": 0, "hint": "Try fewer or other words. Kinds: op, tool, shape, hardware, mechanism, data, part."}, []
    shown = rows[(page - 1) * PAGE:page * PAGE]
    return {"found": len(rows), "matches": {r["name"]: r["what"] for r in shown},
            **({"next": f"page={page + 1}"} if len(rows) > page * PAGE else {}),
            "hint": "Ask again with name=\"<one of these>\" for its details."}, []


def _hardware(text: str) -> dict | None:
    if not re.search(r"\bm\s?\d|\d+\s*x\s*\d+\s*x|\b\d{3,4}\b", text.lower()):
        return None
    from .tools.fasteners import resolve
    hole = re.search(r"\bm\s?\d+(?:\.\d+)?\b", text.lower()) if re.search(r"\b(hole|drill|clearance|tapping)", text.lower()) else None
    if hole:
        text = f"{hole[0]} socket head cap screw"
    found = resolve(text)
    if found["ok"] and found.get("class", "").endswith("Screw"):
        found.update(_holes(found))
    if hole and "clearance_hole_mm" in found:
        found["kind"] = f"clearance hole {found['clearance_hole_mm']:g} mm, tapping hole {found['tapping_hole_mm']:g} mm for a screw"
    return found


def _holes(found: dict) -> dict:
    """The two holes a screw needs, from the same table as the screw."""
    from importlib import import_module
    screw = getattr(import_module("bd_warehouse.fastener"), found["class"])
    free, tap = screw.clearance_hole_data.get(found["size"].split("-")[0]), screw.tap_hole_data.get(found["size"])
    return {"clearance_hole_mm": free["Normal"], "tapping_hole_mm": tap["Soft"]} if free and tap else {}


def details(name: str) -> dict:
    kind, _, rest = name.partition(":")
    rest = rest.strip()
    if kind == "op" and rest in _OPS:
        if rest == "steps":
            from forma_cad.hands import GUIDE
            return {"name": name, **_OPS[rest], "more": GUIDE}
        return {"name": name, **_OPS[rest]}
    if kind in ("tool", "shape"):
        from forma_cad.catalogue import MODIFIER_PARAMS, PRIMITIVE_PARAMS
        table = MODIFIER_PARAMS if kind == "tool" else PRIMITIVE_PARAMS
        if rest in table:
            params = {}
            for p in table[rest]:
                if p.name == "target":
                    continue
                text = p.description + (f" ({p.units})" if p.units else "")
                edge = [f"min {p.minimum:g}"] if p.minimum is not None else []
                edge += [f"max {p.maximum:g}"] if p.maximum is not None else []
                params[p.name] = f"{text}; default {json.dumps(p.default)}" + (f"; {', '.join(edge)}" if edge else "")
            example = {"type": rest, "params": {p.name: p.default for p in table[rest] if p.name not in ("target", "center") and p.default is not None}}
            if kind == "tool" and any(p.name == "target" for p in table[rest]):
                example["target"] = ["e1", "e2"] if rest in ("fillet", "chamfer") else "f1"
            return {"name": name, "params": params, "use": {"tool": "gary_edit", "op": "feature.add", "args": example}}
    if kind == "hardware":
        found = _hardware(rest) or {"ok": False, "errors": ["Give the size too, such as \"M6 socket head cap screw 20 long\"."]}
        if not found["ok"]:
            raise InputError(found["errors"][0], hint=f"Known: {', '.join(_HARDWARE)}." + (f" Sizes: {', '.join(found['sizes'])}." if found.get("sizes") else ""))
        keep = {k: v for k, v in found.items() if k not in ("ok", "table", "usage", "licence", "class", "module") and v is not None}
        if found.get("class", "").endswith(("Screw", "Nut")) and _mechanisms():
            var = "nut" if found["class"] == "HexNut" else "screw"
            keep["real_thread"] = f"The snippet has a plain shank. from domains.mechanisms.threads import threaded; {var} = threaded({var}) cuts the thread and stays one solid."
        return {"name": name, **keep, "use": "Put `snippet` in gary_run. It is a solid; place it with Pos(x, y, z) * it."}
    if kind == "mechanism":
        module, _, function = rest.partition(".")
        if function in _mechanisms().get(module, ()):
            signature, text = _function(module, function)
            return {"name": name, "signature": signature, "about": (text or "")[:1500],
                    "use": f"from domains.mechanisms.{module} import {function}"}
    if kind == "data" and rest in _data():
        return {"name": name, "value": _data()[rest][1]}
    if kind == "part" and rest in _parts():
        return _part(name, _parts()[rest])
    from difflib import get_close_matches
    near = get_close_matches(name, [key for key, _ in index()], 4, 0.5)
    raise InputError(f"there is nothing called {name!r}", hint=f"Did you mean {', '.join(near)}?" if near else "Search with query first.")


def _part(name: str, row: dict) -> dict:
    from .place import install_line
    path = os.path.join(MARINE, "parts", row["category"], row["id"] + ".step")
    if not os.path.exists(path):
        raise InputError(f"the file of {name} is not installed", hint=f"Install the parts library: {install_line('parts')}")
    with open(path, "rb") as stream:
        if stream.read(20).startswith(b"version https://git"):
            raise InputError(f"the file of {name} was not downloaded with the code", hint="Run: git lfs pull --include=\"domains/marine/parts/**\"")
    from .kernel import measure
    from . import facts
    measured = measure(path)
    from forma_cad.geometry import load_shape
    found = facts.hole_groups(facts.holes(load_shape(path)))
    return {"name": name, "what": row["name"], **({"note": "Simplified: the outer form, without details."} if row.get("simplified") else {}), "size": measured["size"], "from": measured["bbox_min"], "volume": measured["volume"],
            **({"holes": found} if found else {}), "path": path, "use": f"import_step({path!r}) in gary_run"}
