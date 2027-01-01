"""The small spec saved with a project, and what "to spec" means.

    {"size": [80, 50, 24], "volume": 26120, "solids": 1, "holes": [{"diameter": 3, "count": 4}],
     "wall_min": 1.6, "tolerance": 0.05}

A part is built in steps, so an item can be *open* (not there yet) without anything being wrong. An
item that was met by the accepted part and is not met by the new one is *broken*, and a run that
breaks one does not replace the accepted part.
"""
from __future__ import annotations

import math

KEYS = ("size", "volume", "solids", "holes", "wall_min", "tolerance", "volume_tolerance_pct")
_OLD = {"bbox": "size", "min_wall": "wall_min", "wall": "wall_min"}


class SpecError(ValueError):
    pass


def _positive(name, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise SpecError(f"expected.{name} must be a number above 0, not {value!r}")
    return float(value)


def clean(given: dict) -> dict:
    """Checked values. None means: take this item out of the spec."""
    if not isinstance(given, dict):
        raise SpecError(f"expected must be an object with any of {', '.join(KEYS)}")
    out = {}
    for name, value in given.items():
        key = _OLD.get(name, name)
        if key not in KEYS:
            raise SpecError(f"expected has no {name!r}: use {', '.join(KEYS)}")
        if value is None:
            out[key] = None
        elif key == "size":
            if not isinstance(value, (list, tuple)) or len(value) != 3:
                raise SpecError("expected.size must be [x, y, z] in mm")
            out[key] = [_positive("size", v) for v in value]
        elif key == "solids":
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise SpecError("expected.solids must be a whole number of 1 or more")
            out[key] = value
        elif key == "holes":
            if isinstance(value, dict):
                value = [value]
            if not isinstance(value, list) or not all(isinstance(h, dict) and set(h) <= {"diameter", "count"} and "diameter" in h for h in value):
                raise SpecError('expected.holes must be a list like [{"diameter": 3, "count": 4}]')
            out[key] = [{"diameter": _positive("holes.diameter", h["diameter"]), "count": int(h.get("count", 1))} for h in value]
        elif key == "wall_min" and isinstance(value, dict):
            out[key] = _positive(key, value.get("mm"))
        else:
            out[key] = _positive(key, value)
    return out


def merged(spec: dict, given: dict) -> dict:
    both = {**spec, **clean(given)}
    return {k: v for k, v in both.items() if v is not None}


def check(spec: dict, facts: dict, wall: dict | None = None) -> list[dict]:
    """One row per item: {item, want, got, ok}. `ok` is None when it could not be measured."""
    rows = []
    slack = spec.get("tolerance", 0.05)
    if "size" in spec:
        rows.append({"item": "size", "want": spec["size"], "got": facts["size"],
                     "ok": all(abs(a - b) <= slack for a, b in zip(spec["size"], facts["size"]))})
    if "volume" in spec:
        share = spec.get("volume_tolerance_pct", 0.5) / 100
        rows.append({"item": "volume", "want": spec["volume"], "got": round(facts["volume"], 1),
                     "ok": abs(facts["volume"] - spec["volume"]) <= spec["volume"] * share})
    if "solids" in spec:
        rows.append({"item": "solids", "want": spec["solids"], "got": facts["solids"], "ok": facts["solids"] == spec["solids"]})
    for hole in spec.get("holes", ()):
        have = sum(h["count"] for h in facts["holes"] if abs(h["diameter"] - hole["diameter"]) <= max(slack, 0.01))
        rows.append({"item": f"holes d{hole['diameter']:g}", "want": hole["count"], "got": have, "ok": have == hole["count"]})
    if "wall_min" in spec:
        got = wall["min"] if wall else None
        rows.append({"item": "wall_min", "want": spec["wall_min"], "got": got,
                     "ok": None if got is None else got >= spec["wall_min"] - 0.01, **({"at": wall["at"]} if wall else {})})
    return rows


def summary(rows: list[dict]) -> str:
    """One line: "met", or what is still open."""
    if not rows:
        return "no spec"
    left = [f"{r['item']} is {_text(r['got'])}, wanted {_text(r['want'])}" for r in rows if not r["ok"]]
    return f"met ({len(rows)} of {len(rows)})" if not left else f"{len(rows) - len(left)} of {len(rows)} met; open: " + "; ".join(left)


def _text(value) -> str:
    if value is None:
        return "not measured"
    if isinstance(value, list):
        return " x ".join(f"{v:g}" for v in value)
    return f"{value:g}"


def broken(before: list[dict], after: list[dict]) -> list[dict]:
    """Rows the accepted part met and the new one does not. An item whose wanted value was changed is
    not lost: it was changed on purpose, and shows as open until the part meets it."""
    met = {r["item"]: r["want"] for r in before if r["ok"]}
    return [r for r in after if r["ok"] is False and met.get(r["item"]) == r["want"]]
