"""The printers GaryCAD knows, with the size each can print. The one list: the checks, the slicer and the
studio (`GET /forma/config`) all read it.

`size` is width, depth and height in mm, as the maker's page at `link` gives it."""
from __future__ import annotations

import math
import os

from .errors import InputError

PRINTERS = [
    {"id": "prusa-core-one-l", "name": "Prusa CORE One L", "size": [300, 300, 330],
     "link": "https://www.prusa3d.com/product/prusa-core-one-l-2/"},
    {"id": "voron-2.4-350", "name": "Voron 2.4 350", "size": [350, 350, 330],
     "link": "https://docs.vorondesign.com/hardware.html"},
    {"id": "flashforge-adventurer-5m", "name": "FlashForge Adventurer 5M", "size": [220, 220, 220],
     "link": "https://www.flashforge.com/products/adventurer-5m-3d-printer"},
    {"id": "elegoo-centauri-carbon-2", "name": "Elegoo Centauri Carbon 2", "size": [256, 256, 256],
     "link": "https://global.elegoo.com/products/centauri-carbon-2"},
    {"id": "bambu-lab-x1", "name": "Bambu Lab X1", "size": [256, 256, 256],
     "link": "https://wiki.bambulab.com/en/knowledge-sharing/print-volume-limitations"},
    {"id": "bambu-lab-p1", "name": "Bambu Lab P1", "size": [256, 256, 256],
     "link": "https://wiki.bambulab.com/en/knowledge-sharing/print-volume-limitations"},
    {"id": "bambu-lab-a1", "name": "Bambu Lab A1", "size": [256, 256, 256],
     "link": "https://bambulab.com/en/a1/tech-specs"},
]
CLEARANCE_MM = 0.2          # the gap on each side of two printed parts that go into each other
OWN = {"id": "own", "name": "My own size", "size": None, "link": None}


def listed() -> list[dict]:
    """Every choice, "my own size" last. That one has no size until the person gives it."""
    return [*PRINTERS, OWN]


def find(given: dict | None = None) -> dict:
    """The printer a request names, `{id}` or `{size: [x, y, z]}`. With nothing given: GARY_BED_MM
    ("250x220" or "250x220x270") when it is set, else the first of the list."""
    if not given:
        own = os.environ.get("GARY_BED_MM")
        if not own:
            return PRINTERS[0]
        try:
            size = [float(part) for part in own.lower().split("x")]
        except ValueError:
            raise InputError(f"GARY_BED_MM is {own!r}", hint="Write it as 250x220x270, in mm.") from None
        return {**OWN, "size": _checked(size + size[1:] if len(size) == 2 else size)}
    unknown = sorted(set(given) - {"id", "size"})
    if unknown:
        raise InputError(f"a printer has no {unknown[0]!r}", hint="Give its id, or a size of three numbers.")
    name = given.get("id")
    if given.get("size") is not None:
        if name not in (None, OWN["id"]):
            raise InputError("give a printer's id or your own size, not both")
        return {**OWN, "size": _checked(given["size"])}
    for printer in PRINTERS:
        if printer["id"] == name:
            return printer
    if name == OWN["id"]:
        raise InputError("your own printer needs a size", hint="Give size as width, depth and height in mm.")
    raise InputError(f"there is no printer {name!r}", hint=f"Use one of: {', '.join(p['id'] for p in listed())}.")


def _checked(size) -> list[float]:
    if (not isinstance(size, list) or len(size) != 3
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 for v in size)):
        raise InputError(f"a printer's size is three numbers above 0, not {size!r}",
                         hint="Give width, depth and height in mm.")
    return size
