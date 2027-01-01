"""Measure a STEP the way a spec is checked: overall size and volume, in millimetres.

This is the channel the repair loop was missing. `nim/generate.py` used to feed a model back
only the exception text, so code that ran clean and built the wrong object came back as
success. On 2026-09-04 three of eight NVIDIA models produced exactly that: right bounding
box, wrong volume, a hole missing. Nothing in the loop could see it.

Measurement runs in the worker, as the generator does: OCCT can take the interpreter down, and a
measurement must never take the loop with it.
"""

from __future__ import annotations

import math
import os
import re

from forma_cad import errors, stop, worker


def measure_step(step_path: str, timeout: int = 60) -> dict | None:
    """Return {"size": [x, y, z], "bbox_min", "bbox_max", "volume", "holes"} in mm / mm3, or None if
    the file cannot be measured (the caller reports that as a fact, never as a pass)."""
    try:
        return worker.call("nim.measure:_measure_file", {"path": os.path.abspath(step_path)}, timeout)
    except stop.Stopped:
        raise
    except errors.OpError:
        return None


def _measure_file(path: str) -> dict:
    """In the worker: the tight box (no triangulation slack), the exact volume, and the diameters of the round holes."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone

    from forma_cad.occt import StepReader, tight
    reader = StepReader()
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise ValueError("STEP read failed")
    reader.TransferRoots()
    shape = reader.OneShape()
    box = [round(value, 4) for value in tight(shape)]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return {"size": [round(high - low, 4) for low, high in zip(box[:3], box[3:])],
            "bbox_min": box[:3], "bbox_max": box[3:], "volume": round(props.Mass(), 3), "holes": _round_holes(shape)}


def _round_holes(shape) -> list[float]:
    """Every diameter that a round hole of the shape has, smallest first."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer

    from forma_cad.occt import as_face
    found, walk = set(), TopExp_Explorer(shape, TopAbs_FACE)
    while walk.More():
        face = as_face(walk.Current())
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() == GeomAbs_Cylinder:
            round_, inward = surface.Cylinder(), face.Orientation() == TopAbs_REVERSED
            if inward == round_.Position().Direct():      # its material is outside of it
                found.add(round(round_.Radius() * 2, 3))
        walk.Next()
    return sorted(found)


# What the model is asked to write at the top of its code, so the loop can hold it to its own
# stated target. Either line may be absent; a spec caller can pass `expected` explicitly instead.
_BBOX_RE = re.compile(
    r"^\s*#\s*EXPECTED_BBOX_MM\s*[:=][ \t]*([^\r\n]*)", re.I | re.M
)
_VOLUME_RE = re.compile(r"^\s*#\s*EXPECTED_VOLUME_MM3\s*[:=][ \t]*([^\r\n]*)", re.I | re.M)

# WO-128. A bounding box cannot see a surface: R4's mountain measured exactly right and looked
# like a brick, because a "5 mm relief" delivered 1.2 mm. These two declarations point the same
# machinery at the face and at the wall.
#   # EXPECTED_RELIEF_MM: 2..13 sd>1.5 face=+Y window=-130,-40,28,70
#   # EXPECTED_MIN_WALL_MM: 1.6 around=12.0,-40.0,30.0 dia=20
_RELIEF_RE = re.compile(r"^\s*#\s*EXPECTED_RELIEF_MM\s*[:=][ \t]*([^\r\n]*)", re.I | re.M)
_MIN_WALL_RE = re.compile(r"^\s*#\s*EXPECTED_MIN_WALL_MM\s*[:=][ \t]*([^\r\n]*)", re.I | re.M)
_FACES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")


def _parse_relief(text: str):
    """'2..13 sd>1.5 face=+Y' -> {"min":2.0,"max":13.0,"sd":1.5,"face":"+Y"}. The raw text is
    returned unchanged when it does not parse, so validate_expected can name the problem."""
    m = re.search(r"(-?[\d.]+)\s*\.\.\s*(-?[\d.]+)", text or "")
    if not m:
        return (text or "").strip()
    out = {"min": float(m.group(1)), "max": float(m.group(2))}
    sd = re.search(r"sd\s*>\s*(-?[\d.]+)", text or "", re.I)
    if sd:
        out["sd"] = float(sd.group(1))
    face = re.search(r"face\s*=\s*([+-][XYZxyz])", text or "")
    out["face"] = face.group(1).upper() if face else "+Y"
    win = re.search(r"window\s*=\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)",
                    text or "", re.I)
    if win:
        out["window"] = [float(win.group(i)) for i in (1, 2, 3, 4)]
    return out


def _parse_min_wall(text: str):
    """'1.6 around=12,-40,30 dia=20' -> {"mm":1.6,"around":[12,-40,30],"dia":20}.

    `stat=p05` holds the part to the 5th percentile instead of the single thinnest sample, for
    the same reason relief is p98-p02: on a generated organic mesh the thinnest ray usually
    finds a sliver triangle, not a wall. MEASURED 2026-09-06: the mountain concept as
    delivered reads min 0.123 mm and p05 0.616 mm over the whole part, before anything is cut.

    **p05 is a percentile criterion, not a minimum-wall guarantee.** It discards the thinnest
    5 % of samples and can hide a real knife edge (the R5 mountain's 0.018 mm ridge is one).
    The absolute `min` and its `hit_bbox` always ride on `measured.min_wall` beside the p05;
    when a real minimum matters, read those, or declare `stat=min` and a region."""
    m = re.match(r"\s*(-?[\d.]+)", text or "")
    if not m:
        return (text or "").strip()
    out = {"mm": float(m.group(1))}
    around = re.search(r"around\s*=\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)", text or "", re.I)
    if around:
        out["around"] = [float(around.group(i)) for i in (1, 2, 3)]
    dia = re.search(r"dia\s*=\s*([\d.]+)", text or "", re.I)
    if dia:
        out["dia"] = float(dia.group(1))
    stat = re.search(r"stat\s*=\s*(min|p05)", text or "", re.I)
    if stat:
        out["stat"] = stat.group(1).lower()
    return out


def parse_declared(code: str) -> dict:
    """Pull the model's own declared target out of its code comments."""
    expected: dict = {}
    m = _BBOX_RE.search(code or "")
    if m:
        try:
            expected["bbox"] = [float(v.strip()) for v in re.split(r"[x×*,]", m.group(1))]
        except ValueError:
            expected["bbox"] = m.group(1)  # Preserve malformed declarations for validation.
    m = _VOLUME_RE.search(code or "")
    if m:
        try:
            expected["volume"] = float(m.group(1))
        except ValueError:
            expected["volume"] = m.group(1)
    m = _RELIEF_RE.search(code or "")
    if m:
        expected["relief"] = _parse_relief(m.group(1))
    m = _MIN_WALL_RE.search(code or "")
    if m:
        expected["min_wall"] = _parse_min_wall(m.group(1))
    return expected


_NUMBER = r"(?<![A-WYZa-wyz_\d.,])\d+(?:[.,]\d+)?"
_BLOCK = re.compile(rf"({_NUMBER}) ?(?:mm|cm)? ?(?:x|\u00d7|by) ?({_NUMBER}) ?(?:mm|cm)? ?(?:x|\u00d7|by) ?({_NUMBER})", re.I)


def other_size(measured: dict, request: str) -> str | None:
    """A sentence for the person when the part's outside is not what the request says: "60 x 40 x 5" is not there, or, where
    sizes are given another way, none of them is. It can be right all the same: the 5 mm plate may have 10 mm posts."""
    def number(text):
        return float(text.replace(",", "."))
    size, times = measured["size"], 10 if re.search(r"cm\b", request, re.I) else 1
    came = f"It came out as {' x '.join(f'{value:g}' for value in size)} mm."
    block = _BLOCK.search(request)
    if block:
        asked = [number(value) * times for value in block.groups()]
        same = all(abs(a - b) < 0.05 for a, b in zip(sorted(asked), sorted(size)))
        return None if same else f"{came} You asked for {' x '.join(f'{value:g}' for value in asked)} mm."
    asked = [number(value) for value in re.findall(_NUMBER, request)]
    units = [1, times] + [by for word, by in ((r"inch|\din\b|\d in\b|\"", 25.4), (r"radius|\br\b", 2)) if re.search(word, request, re.I)]
    if len(asked) < 2 or any(abs(have - value * by) < 0.05 for have in size for value in asked for by in units):
        return None
    return f"{came} None of these sizes is in your request."


_KINDS_OF_HOLE = r"(?:(?:through|clearance|mounting|screw|bolt|pilot|round|drilled|cent(?:re|er|ral)|diameter|dia|wide|straight|plain|small)\s+)*"
_HOLES_ASKED = (re.compile(rf"(\d+(?:[.,]\d+)?)[ -]?(mm|cm)[ -]+{_KINDS_OF_HOLE}holes?\b", re.I),
                re.compile(r"\bholes?\s+(?:of\s+)?(\d+(?:[.,]\d+)?) ?(mm|cm)\s+(?:in\s+)?(?:diameter|dia\b|across|wide)", re.I))


def hole_amiss(measured: dict, request: str, code: str) -> tuple[str, str] | None:
    """A hole that a request gives a diameter for and the part does not have, told to the person and to the model.
    Models write the diameter where the radius goes, and the part is accepted. A little play is no mistake."""
    asked = [float(size.replace(",", ".")) * (10 if unit.lower() == "cm" else 1) for find in _HOLES_ASKED for size, unit in find.findall(request)]
    missing = next((size for size in asked if not any(0.85 * size < hole < 1.2 * size for hole in measured["holes"])), None)
    if missing is None:
        return None
    there = " and ".join(f"{hole:g}" for hole in measured["holes"][:3])
    has = f"round holes of {there} mm" if len(measured["holes"]) > 1 else f"one of {there} mm" if there else "no round hole"
    wide = re.search(rf"^.*\b(?:Cylinder|\w*Hole|Circle)\(\s*(?:radius\s*=\s*)?{re.escape(f'{missing:g}')}(?:\.0*)?\s*[,)].*$", code, re.M)
    where = f"This line has the diameter where the radius goes: `{wide.group().strip()}`. Write {missing / 2:g} there in place of {missing:g}." if wide \
        else f"Cylinder(radius, height) and Hole(radius, depth) take the radius, here {missing / 2:g}, and the hole must go through material."
    return (f"You asked for a {missing:g} mm hole. The part has {has}.",
            f"The request asks for a hole with a diameter of {missing:g} mm. The part has {has}. {where}")


def check_expected(
    measured: dict | None,
    expected: dict | None,
    *,
    bbox_tol_mm: float = 0.05,
    bbox_tol_rel: float = 0.0,
    volume_tol_rel: float = 0.005,
) -> str | None:
    """Compare a measurement against a target. Returns None on pass, else a message that
    carries the numbers, written for the model that has to fix the part."""
    try:
        validate_expected(expected)
    except ValueError as e:
        return str(e)
    if not isinstance(measured, dict) or not _positive_vector(measured.get("size")) or not _positive(measured.get("volume")):
        return "The STEP was written but could not be measured, so it cannot be accepted."
    if not expected:
        return None
    problems: list[str] = []
    exp_bbox = expected.get("bbox")
    if exp_bbox and len(exp_bbox) == 3:
        got = measured["size"]
        off = []
        for axis, (g, e) in zip("XYZ", zip(got, exp_bbox)):
            tol = max(bbox_tol_mm, abs(e) * bbox_tol_rel)
            if abs(g - e) > tol:
                off.append(f"{axis} {g:g} mm (required {e:g})")
        if off:
            note = ""
            if sorted(round(v, 2) for v in got) == sorted(round(v, 2) for v in exp_bbox):
                note = " The sizes match but on the wrong axes: the part is oriented differently from the spec."
            problems.append(
                "Bounding box is wrong: " + ", ".join(off)
                + f". Measured {got[0]:g} x {got[1]:g} x {got[2]:g} mm, required "
                + f"{exp_bbox[0]:g} x {exp_bbox[1]:g} x {exp_bbox[2]:g} mm." + note
            )
    exp_vol = expected.get("volume")
    if exp_vol:
        got_v = measured["volume"]
        if abs(got_v - exp_vol) > abs(exp_vol) * volume_tol_rel:
            delta = got_v - exp_vol
            hint = (
                "material is missing (a boss or wall was not built, or a cut is too large)"
                if delta < 0 else
                "there is too much material (a hole, pocket or cut is missing or too small)"
            )
            problems.append(
                f"Volume is wrong: measured {got_v:.2f} mm3, required {exp_vol:.2f} mm3 "
                f"({delta:+.2f} mm3, {delta / exp_vol * 100:+.2f}%): {hint}."
            )

    # WO-128: relief and wall are ranges, not the 0.05 mm of a bbox — the declaration carries
    # its own bounds. Both need `measured` to have been taken WITH the target (measure_fields);
    # a target that asks for them and a measurement that does not carry them is a fail, not a
    # pass, or the gate would go green on the thing it exists to catch.
    # A value that is not a finite number is not a measurement. `NaN < 1` is False, so without
    # this a NaN wall or relief would sail through the comparison as a pass (verification,
    # 2026-09-06). The measurement side never produces NaN today, which is exactly why the
    # gate must not depend on that.
    exp_relief = expected.get("relief")
    if exp_relief:
        got = (measured or {}).get("relief")
        if (not isinstance(got, dict) or got.get("hits", 0) == 0
                or not _finite(got.get("relief")) or not _finite(got.get("sd"))):
            problems.append(
                f"Relief on face {exp_relief.get('face', '+Y')} was required "
                f"({exp_relief['min']:g}..{exp_relief['max']:g} mm) but could not be measured"
                + (f" (relief {got.get('relief')!r}, sd {got.get('sd')!r})."
                   if isinstance(got, dict) and got.get("hits", 0) else "."))
        else:
            r, sd = got["relief"], got["sd"]
            if r < exp_relief["min"] or r > exp_relief["max"]:
                problems.append(
                    f"Relief is wrong: face {got['face']} measures {r:.2f} mm "
                    f"(p98-p02 of ray depth), required {exp_relief['min']:g}.."
                    f"{exp_relief['max']:g} mm. "
                    + ("The face is flatter than the spec: the field is not reaching the "
                       "surface, or its amplitude is being normalised away."
                       if r < exp_relief["min"] else
                       "The face is deeper than the spec: the carve is eating the part."))
            elif "sd" in exp_relief and sd <= exp_relief["sd"]:
                problems.append(
                    f"Relief spread is wrong: face {got['face']} measures sd {sd:.2f} mm, "
                    f"required over {exp_relief['sd']:g}. The depth is there but it is even — "
                    f"a rash of bumps, not masses and re-entrants.")

    exp_wall = expected.get("min_wall")
    if exp_wall:
        got = (measured or {}).get("min_wall")
        if not isinstance(got, dict) or got.get("min") is None:
            problems.append(
                f"A minimum wall of {exp_wall['mm']:g} mm was required but could not be measured.")
        else:
            stat = exp_wall.get("stat", "min")
            value = got.get(stat)
            if not _finite(value):
                problems.append(f"A minimum wall of {exp_wall['mm']:g} mm ({stat}) was "
                                f"required but {stat} could not be measured "
                                f"(got {value!r}).")
            elif value < exp_wall["mm"]:
                where = f" at {got['hit_bbox']}" if got.get("hit_bbox") else ""
                problems.append(
                    f"Wall is too thin: measured {value:.2f} mm ({stat} of "
                    f"{got.get('samples')} ray samples), required at least "
                    f"{exp_wall['mm']:g} mm{where}.")
    return " ".join(problems) if problems else None


def _positive(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _positive_vector(value) -> bool:
    return isinstance(value, (list, tuple)) and len(value) == 3 and all(_positive(v) for v in value)


def validate_expected(expected) -> None:
    """Reject malformed targets before any code generation or provider call."""
    if expected is None:
        return
    if not isinstance(expected, dict) or set(expected) - {"bbox", "volume", "relief", "min_wall"}:
        raise ValueError(
            "expected must be a JSON object containing only bbox, volume, relief and/or min_wall")
    if "bbox" in expected and not _positive_vector(expected["bbox"]):
        raise ValueError("expected.bbox must contain three positive finite numbers in mm")
    if "volume" in expected and not _positive(expected["volume"]):
        raise ValueError("expected.volume must be a positive finite number in mm3")
    if "relief" in expected:
        r = expected["relief"]
        if not isinstance(r, dict) or not all(_finite(r.get(k)) for k in ("min", "max")):
            raise ValueError(
                'expected.relief must be {"face":"+Y","min":2,"max":13[,"sd":1.5,'
                '"window":[u0,u1,v0,v1]]} in mm (declared as "# EXPECTED_RELIEF_MM: 2..13 '
                'sd>1.5 face=+Y window=-130,-40,28,70")')
        if "window" in r and not (isinstance(r["window"], (list, tuple)) and len(r["window"]) == 4
                                  and all(_finite(v) for v in r["window"])):
            raise ValueError("expected.relief.window must be four finite numbers "
                             "(u0, u1, v0, v1) in the face's two in-plane axes, in axis order")
        if r["min"] > r["max"]:
            raise ValueError("expected.relief.min must not exceed expected.relief.max")
        if r.get("face", "+Y") not in _FACES:
            raise ValueError(f"expected.relief.face must be one of {list(_FACES)}")
        if "sd" in r and not _finite(r["sd"]):
            raise ValueError("expected.relief.sd must be a finite number in mm")
    if "min_wall" in expected:
        w = expected["min_wall"]
        if not isinstance(w, dict) or not _positive(w.get("mm")):
            raise ValueError(
                'expected.min_wall must be {"mm":1.6[,"around":[x,y,z],"dia":20]} in mm '
                '(declared as "# EXPECTED_MIN_WALL_MM: 1.6 around=12,-40,30 dia=20")')
        if "around" in w and not (isinstance(w["around"], (list, tuple))
                                  and len(w["around"]) == 3 and all(_finite(v) for v in w["around"])):
            raise ValueError("expected.min_wall.around must be three finite numbers in mm")
        if "dia" in w and not _positive(w["dia"]):
            raise ValueError("expected.min_wall.dia must be a positive finite number in mm")
        if w.get("stat", "min") not in ("min", "p05"):
            raise ValueError('expected.min_wall.stat must be "min" or "p05"')


def _finite(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def measure_fields(step_or_mesh_path: str, expected: dict | None, timeout: int = 180) -> dict:
    """The surface half of the measurement (WO-128): relief and minimum wall, computed only
    when the target asks for them."""
    want = {name: expected[name] for name in ("relief", "min_wall") if name in (expected or {})}
    if not want:
        return {}
    try:
        return worker.call("forma_mcp.kernel:measure_fields", {"path": step_or_mesh_path, "want": want}, timeout)
    except stop.Stopped:
        raise
    except errors.OpError as e:
        return {"error": f"field measurement failed: {e}"}
