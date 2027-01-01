"""GaryCAD NIM — Code generation + validation loop.

Generate build123d Python from natural language → run step pipeline →
inspect geometry → repair if needed → max 3 attempts.
"""

import ast
import os
import re
import time
from pathlib import Path

from forma_cad import errors, stop, worker

from . import corpus, measure, providers
from .client import chat
from .prompts import build_system_prompt, for_model

MAX_ATTEMPTS = 3


def _extract_python(response):
    fenced = re.search(r"```(?:python)?\s*\n(.*?)```", response, re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    if "def gen_step" in response:
        lines = response.strip().split("\n")
        code_lines = []
        in_code = False
        for line in lines:
            # The model's own target lines precede the imports; dropping them would silently
            # remove the measurement gate (nim/measure.py) from an unfenced reply.
            if (line.startswith("from build123d") or line.startswith("import ")
                    or line.startswith("def gen_step") or line.lstrip().startswith("# EXPECTED_")):
                in_code = True
            if in_code:
                code_lines.append(line)
        if code_lines:
            return "\n".join(code_lines)
    return response.strip()


ERROR_CLASSES = {
    "import": {
        "patterns": ["ImportError", "ModuleNotFoundError", "cannot import", "No module named"],
        "instruction": (
            "Fix the imports. Use only: `from build123d import *`. "
            "Do not import build123d submodules directly. "
            "Do not use ocp_vscode, cadquery, or other CAD libraries."
        ),
    },
    "syntax": {
        "patterns": ["SyntaxError", "IndentationError", "unexpected indent", "invalid syntax"],
        "instruction": "Fix the Python syntax error. Check indentation, brackets, and colons.",
    },
    "fillet": {
        "patterns": ["fillet", "Fillet", "chamfer", "Chamfer", "radius", "BRepFilletAPI"],
        "instruction": (
            "The fillet or chamfer radius is too large for the local edge geometry. "
            "Reduce the radius, or apply the fillet earlier before other boolean operations. "
            "Try halving the radius value."
        ),
    },
    "boolean": {
        "patterns": ["BRepAlgoAPI", "Boolean", "BRep_Tool", "TopoDS", "not enough", "empty"],
        "instruction": (
            "A boolean operation failed -- likely the subtractive tool does not intersect the target body. "
            "Check that holes and cuts are positioned within the solid volume. "
            "Ensure extrude depths pass fully through the material for through-holes."
        ),
    },
    "sketch": {
        "patterns": ["no faces", "open wire", "wire is not closed", "BuildSketch", "zero area"],
        "instruction": (
            "The sketch profile is open or invalid. Close all sketch profiles. "
            "Ensure rectangles and circles are complete shapes, not arcs."
        ),
    },
    "gen_step": {
        "patterns": ["gen_step", "has no attribute", "not defined", "NoneType"],
        "instruction": (
            "The gen_step() function is missing, not returning a value, or returning None. "
            "Ensure `def gen_step():` exists and returns a valid Solid via `return part.part`."
        ),
    },
    # The seventh class is not matched on error text: it fires when the code RAN and the
    # measured part does not match the target (see nim/measure.py). The message the model
    # gets carries the measured and required numbers; this is the instruction that follows.
    "geometry": {
        "patterns": [],
        "instruction": (
            "The code ran and produced a solid, but the solid is not the part that was asked "
            "for. Re-read the specification, recompute the target bounding box and volume, "
            "correct the dimensions or the missing/extra feature, and update the two "
            "EXPECTED_ lines to match your corrected arithmetic."
        ),
    },
}


# For the last try. Small models mix the two ways of build123d, `with BuildPart()` and shapes that are added and
# subtracted, and mend one line at a time. This is the way that has the fewest rules. It has names where the numbers
# go: a 3B model gave an example with numbers back as the part.
START_AGAIN = """Do not mend that module. Write a new one without any `with`: make shapes, move them with Pos(x, y, z), and combine them with + and -. Box and Cylinder are centred on the origin. A hole is a Cylinder that is subtracted, longer than the part is thick. Every size has a name at the top. The form, where you write the numbers in place of the dots:

from build123d import *

length = ...  # Length
width = ...  # Width
height = ...  # Height
hole_diameter = ...  # Hole diameter

def gen_step():
    part = Box(length, width, height)                                          # or Cylinder(diameter / 2, height)
    part = part - Pos(0, 0, 0) * Cylinder(hole_diameter / 2, 3 * height)       # a hole in the middle
    return part

Nothing that was not asked for. The part to make is: """


def _letters_lost(code: str) -> tuple[str, str] | None:
    """A text that is made and not kept: `text_on(part, ...)` on a line of its own changes nothing, and nothing
    fails. Told to the person and to the model."""
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func).split(".")[-1] == "text_on":
            return ("The text is not on the part.",
                    f"`text_on` gives the part with the text on it, and line {node.lineno} does not keep it. Write `part = text_on(part, ...)` there, "
                    "outside of any `with`, and return that part.")
    return None


def _classify_error(error_text):
    error_lower = error_text.lower()
    for _, cls in ERROR_CLASSES.items():
        for pattern in cls["patterns"]:
            if pattern.lower() in error_lower:
                return cls["instruction"]
    return "Fix the code error and return ONLY the corrected Python. No explanations."


def _run_step(py_path, step_path, timeout_s=120):
    """Build the script in the warm worker: (ok, what went wrong). WO-129: the cap is the PART's, not
    the tool's. A run that goes over is an error the model can act on."""
    with open(py_path, encoding="utf-8") as f:
        code = f.read()
    built = worker.run(code, timeout=timeout_s, step=step_path, folder=os.path.dirname(os.path.abspath(py_path)),
                       filename=os.path.basename(py_path))
    if built.ok:
        return True, ""
    if built.kind == "op_timeout":
        return False, f"generate exceeded {timeout_s} s (timeout_s={timeout_s}); raise timeout_s for big parts"
    if not built.line:
        return False, f"{built.error} {built.hint or ''}".strip()
    from forma_mcp.explain import hint_for
    source = code.splitlines()[built.line - 1].strip()
    hint = built.hint or hint_for(f"{built.error} {source}")
    return False, f"{built.error} (line {built.line}: {source})" + (f"\n{hint}" if hint else "")


INSPECT_TIMEOUT_S = 60


def _run_inspect(step_path):
    """What the saved STEP holds: (faces, planes and sizes, what went wrong)."""
    try:
        return worker.call("forma_cad.cadgen_cli:inspect_step", {"path": Path(os.path.abspath(step_path))}, INSPECT_TIMEOUT_S), None
    except errors.OpTimeout:
        # WO-137: an inspection that runs over is an inspect error the loop records and asks
        # the model to repair, not an exception that ends the loop with no row written.
        return None, (f"inspection exceeded {INSPECT_TIMEOUT_S} s; the STEP may be too complex "
                      f"to inspect (thousands of faces) — simplify the part")
    except stop.Stopped:
        raise
    except errors.OpError as exc:
        return None, str(exc)


DRAWING_INSTRUCTION = """\
The image is an engineering drawing of a part. Build that part.

FIRST, before you write any code, list what you can see, as a comment block:
- every dimension, the view it appears in, and whether it is a LENGTH or a DIAMETER
- the part's overall X, Y and Z, each taken from a view that actually shows that axis

Then write the code. The rules that trip everyone up:

- A number with the diameter sign (Ø, or "%%c" in a DXF) is a DIAMETER. build123d's Cylinder takes
  a RADIUS. Ø12 means radius=6. Passing 12 as the radius builds a hole twice the size of the one on
  the drawing, and it will look plausible.
- A diameter is NEVER the part's thickness. Thickness is a length, and it comes from a view that
  shows the part edge-on — the FRONT or the RIGHT view. If the top view is 60 x 40 and the front
  view is 60 x 20, the part is 60 x 40 x 20. The Ø12 in the top view is a hole, not a height.
- Reconcile the views. A dimension that appears in two views must mean the same thing in both.
- The isometric view is a picture. Do not take dimensions from it.
- If a dimension you need is genuinely not on the drawing, choose a sensible one and say in a
  comment which numbers you had to invent. Never present a guess as though you had read it.

Units are millimetres unless the drawing says otherwise. Return ONLY Python."""


def generate_from_drawing(
    image_data_url,
    notes,
    project_dir,
    filename,
    model_name=None,
    provider=None,
    expected=None,
    source=None,
):
    """A drawing in, an exact solid out — the other half of the loop (WO-73).

    Sketch -> blueprint has existed for a while (draft the sheet from the body). This is "and vice
    versa": hand GaryCAD a dimensioned drawing and get back a real B-rep, not a mesh impression of one.

    It is the SAME validate -> run -> inspect -> repair loop the text path uses, which is the whole
    reason this is worth doing at all: the model's first answer is usually wrong somewhere, and the
    loop makes it prove itself against OCCT before anyone sees it. The only difference here is that
    the first user message carries an image, and the model has to be one that can see — a text model
    will cheerfully accept the request and then describe the drawing back to you instead of building
    it, which is why the caller is forced onto a vision model rather than trusted to pick one.
    """
    from .models import DEFAULT_VISION_MODEL, VISION_MODELS

    lane = provider or providers.current()
    if lane == providers.OWN:
        provider = lane         # which of its models can see, only the service knows; it says so itself
    elif model_name is None:
        model_name = DEFAULT_VISION_MODEL
    if lane != providers.OWN and model_name not in VISION_MODELS:
        raise ValueError(
            f"{model_name!r} cannot see. Reading a drawing needs one of: {sorted(VISION_MODELS)}"
        )

    seed = [
        {"role": "system", "content": build_system_prompt("")},
        {
            "role": "user",
            # OpenAI-shaped multimodal content; NVIDIA's endpoint speaks the same dialect.
            "content": [
                {"type": "text", "text": DRAWING_INSTRUCTION + (f"\n\nAlso: {notes}" if notes else "")},
                {"type": "image_url", "image_url": {"url": image_data_url}},
            ],
        },
    ]
    return _repair_loop(seed, project_dir, filename, model_name, provider,
                        expected=expected, path="drawing", source=source)


def generate_from_description(
    description,
    project_dir,
    filename,
    forma_root,
    model_name=None,
    provider=None,
    expected=None,
    timeout_s=120,
    source=None,
):
    """`expected`, when given, is {"bbox": [x, y, z], "volume": mm3} from the caller's own
    spec and overrides whatever the model declares; otherwise the model's EXPECTED_ lines are
    the target. Either way the finished STEP is measured and a mismatch is fed back.

    `provider="mac"` hands the request to Multi-Agent CAD in its own venv (nim/mac.py) and
    measures what comes back the same way.

    `source` (WO-138) names the public dataset the description came from, so every corpus row
    this run writes carries its origin and the export can hold back what does not ship."""
    if provider == "mac":
        from .mac import generate_via_mac
        return generate_via_mac(description, project_dir, filename, forma_root,
                                model_name=model_name, expected=expected)
    seed = [
        {"role": "system", "content": build_system_prompt(description)},
        {"role": "user", "content": description},
    ]
    return _repair_loop(seed, project_dir, filename, model_name, provider,
                        expected=expected, path="description", timeout_s=timeout_s,
                        source=source)


def _repair_loop(
    messages,
    project_dir,
    filename,
    model_name=None,
    provider=None,
    expected=None,
    path="description",
    timeout_s=120,
    source=None,
):
    """Ask, run, inspect, and hand the errors back until OCCT is satisfied or we run out of tries.

    Shared by the text and the drawing paths — the only thing that differs between them is the seed
    message, and a repair loop that only one of them benefited from would be a strange thing to own.
    """
    try:
        measure.validate_expected(expected)
        from forma_mcp.tools._names import generation_paths
        py_path, step_path = generation_paths(project_dir, filename)
    except ValueError as e:
        return {"ok": False, "errors": [str(e)]}

    # Pick the first ready provider in the chain (cloud -> local fallback) up
    # front, so every repair attempt uses the same lane and we never burn a
    # paid call on a provider that's obviously misconfigured.
    effective_provider, probe = providers.select_effective(provider)
    for fixed in messages[:1]:
        fixed["content"] = for_model(fixed["content"], effective_provider)

    step_dir = os.path.dirname(step_path)
    os.makedirs(step_dir, exist_ok=True)

    # WO-124: every attempt in this loop is a cycle, and the failing ones are the half the
    # corpus never had. Recorded inside the loop, not only on the final success.
    def _cycle(source_code, elapsed_s, **kw):
        try:
            corpus.record_cycle(project=os.path.basename(project_dir), filename=filename,
                                code=source_code, provider=effective_provider, path=path,
                                elapsed_s=elapsed_s, source=source,
                                **kw)
        except Exception:  # noqa: BLE001 — capture must never fail the loop
            pass

    built = None          # the last one that made a part, though not the one that was meant
    last_error = "Unknown error"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempt_started = time.time()
        stop.say("the model is at work" if attempt == 1 else f"the model is mending it, try {attempt} of {MAX_ATTEMPTS}")
        response = chat(messages, model_name=model_name, provider=effective_provider)
        code = _extract_python(response)

        with open(py_path, "w", encoding="utf-8") as f:
            f.write(code)

        stop.say("building it")
        ok, output = _run_step(py_path, step_path, timeout_s)

        if not ok:
            last_error = output
            _cycle(code, time.time() - attempt_started, errors=[output])
            # What is known about this very mistake comes before what is said about its class.
            wrong, _, hint = output.partition("\n")
            fix_instruction = hint or _classify_error(wrong)
            if attempt == MAX_ATTEMPTS - 1 and path == "description":
                fix_instruction += f"\n\n{START_AGAIN}{messages[1]['content']}\n"
            messages.append({"role": "assistant", "content": response})
            messages.append({
                "role": "user",
                "content": (
                    f"The code failed to generate a valid STEP file. Error:\n{wrong}\n\n"
                    f"{fix_instruction}\n"
                    "Return ONLY the corrected COMPLETE Python module. No explanations."
                ),
            })
            continue

        built = None      # its file is overwritten
        stop.say("measuring it")
        inspection, inspect_err = _run_inspect(step_path)
        if inspect_err:
            last_error = inspect_err
            _cycle(code, time.time() - attempt_started, errors=[inspect_err])
            fix_instruction = _classify_error(inspect_err)
            messages.append({"role": "assistant", "content": response})
            messages.append({
                "role": "user",
                "content": (
                    f"STEP generated but inspection failed:\n{inspect_err}\n\n"
                    f"{fix_instruction}\n"
                    "Return ONLY the corrected COMPLETE Python module."
                ),
            })
            continue

        # The gate the loop never had: measure the part and hold it to the target. The target
        # is the caller's spec when one was passed, else the model's own EXPECTED_ lines. A
        # part with no target at all still gets measured, so the caller sees the numbers.
        measured = measure.measure_step(step_path)
        target = expected or measure.parse_declared(code)
        if measured and target:
            measured.update(measure.measure_fields(step_path, target))
        problem, doubt = measure.check_expected(measured, target), None
        if not problem and path == "description" and not expected:
            doubt, problem = measure.hole_amiss(measured, messages[1]["content"], code) or (None, None)
        if not problem and path != "drawing":
            doubt, problem = _letters_lost(code) or (doubt, None)
        if problem:
            last_error = problem
            _cycle(code, time.time() - attempt_started, expected=target or None,
                   measured=measured, assertion="fail", assertion_detail=problem,
                   errors=[problem])
            messages.append({"role": "assistant", "content": response})
            messages.append({
                "role": "user",
                "content": (
                    f"The code ran and a STEP was written, but the part is wrong. {problem}\n\n"
                    f"{ERROR_CLASSES['geometry']['instruction']}\n"
                    "Return ONLY the corrected COMPLETE Python module."
                ),
            })
            if measured and measured["volume"] > 0:
                built = {"code": code, "measured": measured, "expected": target, "doubt": doubt}
            continue

        result = {
            "ok": True,
            "code": code,
            "step_path": step_path,
            "inspection": inspection,
            "measured": measured,
            "expected": target or None,
            "assertion": "pass" if target else "none",
            "attempts": attempt,
            "provider": effective_provider,
        }
        _cycle(code, time.time() - attempt_started, expected=target or None, measured=measured,
               assertion="pass" if target else "none", errors=[])
        # WO-119: bank every part that passed, in GaryCAD's own prompt format. Off unless
        # GARY_CORPUS=1; never uploads. `projects/_corpus/` had never been written to.
        first_user = next((m for m in messages if m.get("role") == "user"), {})
        prompt = first_user.get("content")
        if not isinstance(prompt, str):
            prompt = "(drawing input)"
        corpus.record(
            "generate", prompt=prompt,
            params={"code": code, "measured": measured, "expected": target or None,
                    "attempts": attempt, "model": model_name},
            provider=effective_provider, project=os.path.basename(project_dir),
            source=source,
        )
        return result

    if built:
        with open(step_path, encoding="utf-8") as f:
            built["step"] = f.read()
    return {
        "ok": False,
        "code": code,
        "built": built,
        "errors": [f"Failed after {MAX_ATTEMPTS} attempts: {last_error}"],
        "error": f"Failed after {MAX_ATTEMPTS} attempts: {last_error}",
        "last_output": last_error,
        "attempts": MAX_ATTEMPTS,
        "measured": built and built["measured"],
        "expected": expected or None,
        "provider": effective_provider,
        "provider_probe": probe,
    }
