"""What each POST route takes. Checked once, before any route runs, so a misspelt key or text
where a number goes is refused by name instead of being ignored. No kernel import."""
from __future__ import annotations

from . import catalogue
from .errors import InputError

_FEATURE = {"project": "text", "params": "object", "transform": "object", "mode": "text"}
_AI = {"provider": "text", "model": "text", "project": "text", "job": "text", "label": "text"}
_MESH_AI = {"mode": "text", "prompt": "text", "image_b64": "text", "image_type": "text", "seed": "whole",
            "provider": "text", "resolution": "whole", "authorize_paid": "flag"}

ROUTES: dict[str, dict[str, str]] = {
    "/forma/document/op": {"project": "text", "op": "text", "body": "text", "args": "object", "actor": "text",
                           "label": "text", "baseRev": "whole", "preview": "flag"},
    "/forma/document/read": {"project": "text", "bodies": "list", "whole": "flag", "picked": "object"},
    "/forma/document/steps": {"project": "text", "body": "text", "steps": "list", "actor": "text", "label": "text", "baseRev": "whole"},
    "/forma/document/adopt": {"project": "text", "from": "list", "names": "list", "colors": "list", "transforms": "list"},
    "/forma/document/manage": {"project": "text", "do": "text", "name": "text"},
    "/forma/document/stop": {"project": "text"},
    "/forma/document/picture": {"project": "text", "png_b64": "text"},
    "/forma/document/export": {"project": "text", "bodies": "list", "format": "text", "face": "object", "apart": "flag", "printer": "object"},
    "/forma/document/slicer": {"project": "text", "bodies": "list", "slicer": "text"},
    "/forma/document/quote": {"project": "text", "bodies": "list"},
    "/forma/document/folder": {"project": "text"},
    "/forma/document/import": {"project": "text", "filename": "text", "data_b64": "text", "actor": "text", "mm": "number", "from": "text"},
    "/forma/check": {"project": "text", "kinds": "list", "bodies": "list", "clearance": "number", "wall": "number",
                     "printer": "object", "actor": "text"},
    "/forma/ai/generate": {"description": "text", **_AI},
    "/forma/ai/from_drawing": {"image": "text", "notes": "text", **_AI},
    "/forma/ai/edit": {"code": "text", "instruction": "text", **_AI},
    "/forma/ai/steps": {"body": "text", "instruction": "text", "picked": "object", **_AI},
    "/forma/ai/trellis": _MESH_AI,
    "/forma/dfm": {"path": "text", "process": "text"},
    "/forma/provider/key": {"name": "text", "value": "text"},
}

_TYPES = {
    "text": (lambda v: isinstance(v, str), "text"),
    "number": (catalogue.is_number, "a number"),
    "whole": (lambda v: catalogue.is_number(v) and v == int(v), "a whole number"),
    "flag": (lambda v: isinstance(v, bool), "true or false"),
    "object": (lambda v: isinstance(v, dict), "an object"),
    "list": (lambda v: isinstance(v, list), "a list"),
    "point": (lambda v: isinstance(v, list) and len(v) == 3 and all(map(catalogue.is_number, v)),
              "a list of 3 numbers in mm"),
    "any": (lambda v: True, ""),
}


def check_body(path: str, body: dict) -> None:
    """Refuse a key the route does not have, or a value of the wrong type. null counts as absent."""
    allowed = ROUTES.get(path)
    if allowed is None:
        return
    catalogue.check_keys(body, allowed, path)
    for key, value in body.items():
        if value is None:
            continue
        fits, wanted = _TYPES[allowed[key]]
        if not fits(value):
            shown = repr(value)
            raise InputError(f"{key} must be {wanted}, not {shown if len(shown) < 60 else shown[:57] + '...'}")
