"""GaryCAD MCP -- modelled fasteners, bearings and threads from bd_warehouse (WO-117).

`domains/marine/data/metric-fasteners.json` is 48 rows of numbers. bd_warehouse (Apache-2.0,
same author as build123d) is the modelled geometry: ISO 4762 socket head cap screws, ISO 4032
nuts, ISO 7089 washers, ISO 10642 countersunk, ASME B18.3 inch, real helical ISO threads and
ISO 15 ball bearings, all driven by CSV dimension tables. This module turns a plain request
("M6 socket head cap screw, 20 long") into the exact class, size string and a ready build123d
snippet, plus the table row, so a model never draws a screw as a cylinder again.
"""

from __future__ import annotations

import re

# ISO 4762 / 4032 / 7089 / 10642 are the defaults GaryCAD's marine data already standardised on.
_KINDS = [
    # (keywords, class name, fastener_type, human name)
    (("socket head", "cap screw", "shcs", "din912", "din 912", "iso4762", "iso 4762", "allen"),
     "SocketHeadCapScrew", "iso4762", "socket head cap screw"),
    (("countersunk", "flat head", "csk", "din7991", "din 7991", "iso10642", "iso 10642"),
     "CounterSunkScrew", "iso10642", "countersunk screw"),
    (("pan head", "pan screw", "iso14583", "iso 14583"),
     "PanHeadScrew", "iso14583", "pan head screw"),
    (("hex head", "hex bolt", "hex cap", "iso4014", "iso 4014", "iso4017", "iso 4017", "din931", "din 931"),
     "HexHeadScrew", "iso4014", "hex head bolt"),
    (("nut",), "HexNut", "iso4032", "hex nut"),
    (("washer",), "PlainWasher", "iso7089", "plain washer"),
]

_SIZE_RE = re.compile(r"\bM\s?(\d+(?:\.\d+)?)(?:\s*([x×-])\s*(\d+(?:\.\d+)?))?(?:\s*[x×]\s*(\d+(?:\.\d+)?))?", re.I)
_LENGTH_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*(?:long|length)\b|\blength\s*[:=]?\s*(\d+(?:\.\d+)?)", re.I)
_BEARING_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)")
# The common miniature/608-style bearings people name by number; bore x OD x width in mm.
_BEARING_BY_NUMBER = {
    "623": (3, 10, 4), "624": (4, 13, 5), "625": (5, 16, 5), "626": (6, 19, 6), "627": (7, 22, 7),
    "608": (8, 22, 7), "609": (9, 24, 7), "6000": (10, 26, 8), "6001": (12, 28, 8), "6200": (10, 30, 9),
    "6201": (12, 32, 10), "6202": (15, 35, 11), "6203": (17, 40, 12), "6204": (20, 47, 14),
    "mr115": (5, 11, 4), "mr85": (5, 8, 2.5), "mr105": (5, 10, 4), "683": (3, 7, 3), "693": (3, 8, 4),
}


def _dimensions(query: str, match) -> tuple[float, float | None, float | None]:
    nominal = float(match.group(1))
    second = float(match.group(3)) if match.group(3) else None
    length = float(match.group(4)) if match.group(4) else None
    pitch = second
    # M6x20 denotes length; M6x1 and M6-1 denote pitch. A pitch cannot reach
    # the nominal diameter. Three-number notation is nominal x pitch x length.
    if length is None and match.group(2) != "-" and second is not None and second >= nominal:
        pitch, length = None, second
    rest = query[:match.start()] + " " + query[match.end():]
    lm = _LENGTH_RE.search(rest)
    if lm:
        length = next(float(g) for g in lm.groups() if g)
    return nominal, pitch, length


def _sizes_for(cls, fastener_type: str) -> list[str]:
    try:
        return list(cls.sizes(fastener_type))
    except Exception:
        return []


def _pick_size(cls, fastener_type: str, nominal: float, pitch: float | None) -> str | None:
    """bd_warehouse size strings are '<M nominal>-<pitch>'; coarse pitch is the default."""
    sizes = _sizes_for(cls, fastener_type)
    want = f"M{nominal:g}-"
    matches = [s for s in sizes if s.startswith(want)]
    if not matches:
        # Washers (ISO 7089 family) are keyed by nominal only: "M6", not "M6-1".
        return f"M{nominal:g}" if f"M{nominal:g}" in sizes else None
    if pitch is not None:
        for s in matches:
            if s == f"{want}{pitch:g}":
                return s
        return None
    # Coarse pitch is the largest pitch listed for the nominal (ISO 262).
    return max(matches, key=lambda s: float(s.split("-", 1)[1]))


def resolve(query: str) -> dict:
    """Map a plain request to a bd_warehouse part. Never raises: unknowns come back as ok False
    with what would have been needed."""
    q = query.lower()
    try:
        from bd_warehouse import bearing as bd_bearing, fastener as bd_fastener, thread as bd_thread  # noqa: F401
    except ImportError as e:
        return {"ok": False, "errors": [f"bd_warehouse is not installed: {e}"]}

    if "bearing" in q:
        m = _BEARING_RE.search(q)
        dims = None
        if m:
            dims = (float(m.group(1)), float(m.group(2)), float(m.group(3)))
        else:
            for name, d in _BEARING_BY_NUMBER.items():
                if re.search(rf"\b{name}\b", q):
                    dims = tuple(float(v) for v in d)
                    break
        if dims is None:
            return {"ok": False, "errors": ["Say the bearing as bore x OD x width in mm (e.g. 8x22x7) or by number (608, 625, 6201)."],
                    "known_numbers": sorted(_BEARING_BY_NUMBER)}
        size = f"M{dims[0]:g}-{dims[1]:g}-{dims[2]:g}"
        cls = bd_bearing.SingleRowDeepGrooveBallBearing
        available = size in _sizes_for(cls, "SKT")
        return {
            "ok": available, "kind": "deep groove ball bearing", "class": "SingleRowDeepGrooveBallBearing",
            "module": "bd_warehouse.bearing", "size": size, "bearing_type": "SKT",
            "bore_mm": dims[0], "outer_diameter_mm": dims[1], "width_mm": dims[2],
            "snippet": f'from bd_warehouse.bearing import SingleRowDeepGrooveBallBearing\nbearing = SingleRowDeepGrooveBallBearing(size="{size}", bearing_type="SKT")',
            "note": None if available else f"{size} is not in bd_warehouse's SKT table; nearest sizes: {[s for s in _sizes_for(cls, 'SKT') if s.startswith(f'M{dims[0]:g}-')][:6]}",
            "licence": "bd_warehouse Apache-2.0",
        }

    if "thread" in q and not any(k for kws, *_ in _KINDS for k in kws if k in q):
        m = _SIZE_RE.search(query)
        if not m:
            return {"ok": False, "errors": ["Say the thread as M<major>x<pitch> (e.g. M10x1.5) and a length."]}
        major, pitch, length = _dimensions(query, m)
        length = 20.0 if length is None else length
        pitch = pitch or {3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 16: 2.0, 20: 2.5}.get(int(major), 1.0)
        external = "internal" not in q and "tapped" not in q and "nut" not in q
        return {
            "ok": True, "kind": "ISO 60° thread", "class": "thread", "module": "domains.mechanisms.threads",
            "major_diameter_mm": major, "pitch_mm": pitch, "length_mm": length, "external": external,
            "snippet": ("from domains.mechanisms.threads import thread\n" + (
                f"rod = thread({major:g}, {pitch:g}, {length:g})" if external else
                f"part -= Pos(0, 0, 0) * thread({major:g}, {pitch:g}, {length:g}, clearance=0.2)  # from z = 0 up")),
            "note": "One solid. In a print, threads under M6 come out badly: make the tap drill hole, or use a heat-set insert.",
        }

    kind = next((k for k in _KINDS if any(kw in q for kw in k[0])), None)
    if kind is None:
        return {"ok": False, "errors": ["Say what it is: socket head cap screw, countersunk screw, pan head screw, hex head bolt, nut, washer, bearing or thread, with an M size."],
                "kinds": [k[3] for k in _KINDS] + ["bearing", "thread"]}
    keywords, class_name, fastener_type, human = kind
    cls = getattr(bd_fastener, class_name)
    m = _SIZE_RE.search(query)
    if not m:
        return {"ok": False, "errors": [f"Give the size as M<nominal> (e.g. M6) for the {human}."],
                "sizes": _sizes_for(cls, fastener_type)[:20]}
    nominal, pitch, length = _dimensions(query, m)
    size = _pick_size(cls, fastener_type, nominal, pitch)
    if size is None:
        return {"ok": False, "errors": [f"Requested size/pitch {m.group(0)!r} is not in bd_warehouse's {fastener_type} table."],
                "sizes": _sizes_for(cls, fastener_type)[:30]}
    out = {
        "ok": True, "kind": human, "class": class_name, "module": "bd_warehouse.fastener",
        "fastener_type": fastener_type, "size": size, "licence": "bd_warehouse Apache-2.0",
    }
    row = (getattr(cls, "fastener_data", {}) or {}).get(size, {})
    table = {str(k).strip(): v for k, v in row.items() if str(k).startswith(fastener_type) and v not in ("", None)}
    if table:
        out["table"] = table
        # ISO 4762 columns: dk head diameter, k head height, s socket size, t socket depth.
        aliases = {"dk": "head_diameter_mm", "k": "head_height_mm", "s": "socket_size_mm", "t": "socket_depth_mm",
                   "m": "nut_height_mm", "e": "corner_width_mm", "d1": "inner_diameter_mm", "d2": "outer_diameter_mm",
                   "h": "thickness_mm", "short": "shortest_length_mm", "long": "longest_length_mm"}
        for k, v in table.items():
            col = k.split(":", 1)[-1].strip()
            if col in aliases:
                try:
                    out[aliases[col]] = float(v)
                except (TypeError, ValueError):
                    pass
    if class_name in ("SocketHeadCapScrew", "CounterSunkScrew", "PanHeadScrew", "HexHeadScrew"):
        if length is None:
            length = 20.0
            out["note"] = "No length given; 20 mm assumed."
        out["length_mm"] = length
        out["snippet"] = (f'from bd_warehouse.fastener import {class_name}\n'
                          f'screw = {class_name}(size="{size}", length={length:g}, fastener_type="{fastener_type}")')
    elif class_name == "HexNut":
        out["snippet"] = f'from bd_warehouse.fastener import HexNut\nnut = HexNut(size="{size}", fastener_type="{fastener_type}")'
    elif class_name == "PlainWasher":
        out["snippet"] = f'from bd_warehouse.fastener import PlainWasher\nwasher = PlainWasher(size="{size}", fastener_type="{fastener_type}")'
    out["usage"] = ("Inside `with BuildPart() as p:` add `with Locations(...): {class}(...)` with mode=Mode.ADD "
                    "to place it, or build it standalone and `part.part + screw`. For an FDM part the screw is "
                    "usually a bought item: model its clearance hole (see gary_lookup category 'fastener') "
                    "and keep the fastener as a separate solid for the assembly drawing.").replace("{class}", class_name)
    return out
