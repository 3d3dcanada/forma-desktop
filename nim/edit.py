"""GaryCAD NIM — Edit an existing build123d part from a chat instruction.

Sibling to generate.py. Where generate_from_description() builds a part from a
blank natural-language description, edit_from_instruction() takes the CURRENT
build123d source plus a change request ("make the bore 55", "round the top edge
more") and returns the full edited module, then runs the same step -> inspect ->
repair loop. The studio's Ask panel uses it.
"""

import json
import os

from .generate import _repair_loop
from .prompts import build_system_prompt

EDIT_GUIDANCE = (
    "You are editing an EXISTING build123d module, not writing a new one.\n"
    "Apply ONLY the requested change. Preserve everything else exactly — keep all\n"
    "other parameters, dimensions, features and structure byte-for-byte unless the\n"
    "change requires touching them. Do NOT 'improve', round, or rescale numbers the\n"
    "user did not ask you to change. Keep the same gen_step() entry point and the\n"
    "parameter-variables-first style.\n"
    "Return ONLY the COMPLETE updated Python module — no markdown fences, no prose."
)


def _build_edit_message(current_code, instruction, inspection=None, selection=None):
    parts = [EDIT_GUIDANCE, "", "CURRENT MODULE:", "```python", current_code, "```", ""]
    if selection:
        parts.append(f"The user has selected this feature in the viewer: {selection}")
    if inspection:
        facts = _summarize_inspection(inspection)
        if facts:
            parts.append(f"Current geometry facts: {facts}")
    parts.append("")
    parts.append(f"CHANGE REQUESTED: {instruction}")
    return "\n".join(parts)


def _summarize_inspection(inspection):
    """Pull a compact bbox/face summary from an inspect result for prompt context."""
    try:
        tokens = inspection.get("result", inspection).get("tokens") if isinstance(inspection, dict) else None
        if not tokens:
            tokens = inspection.get("tokens") if isinstance(inspection, dict) else None
        if not tokens:
            return ""
        summary = tokens[0].get("summary", {})
        facts = tokens[0].get("entryFacts", {})
        size = facts.get("size")
        return json.dumps({
            "size_mm": [round(v, 2) for v in size] if size else None,
            "faceCount": summary.get("faceCount"),
            "edgeCount": summary.get("edgeCount"),
        })
    except Exception:
        return ""


def edit_from_instruction(
    current_code,
    instruction,
    project_dir,
    filename,
    inspection=None,
    selection=None,
    model_name=None,
    provider=None,
):
    """Edit current_code per instruction, regenerate the STEP, inspect.

    Returns {ok, code, step_path, inspection, attempts, provider} on success, or {ok: False, ...}
    with error context. A change that does not work out, or is stopped, leaves the source and the
    STEP as they were.
    """
    from forma_mcp.tools._names import generation_paths
    try:
        py_path, step_path = generation_paths(project_dir, filename)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "errors": [str(exc)], "measured": None}
    messages = [
        {"role": "system", "content": build_system_prompt(instruction)},
        {"role": "user", "content": _build_edit_message(current_code, instruction, inspection, selection)},
    ]
    original_step = None
    if os.path.isfile(step_path):
        with open(step_path, "rb") as handle:
            original_step = handle.read()
    done = False
    try:
        result = _repair_loop(messages, project_dir, filename, model_name, provider, path="edit")
        done = result["ok"]
        return result
    finally:
        if not done:
            with open(py_path, "w", encoding="utf-8") as f:
                f.write(current_code)
            if original_step is not None:
                with open(step_path, "wb") as handle:
                    handle.write(original_step)
            elif os.path.exists(step_path):
                os.unlink(step_path)
