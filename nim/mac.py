"""The MAC lane (WO-120): `--provider mac` runs Pan-Chera/Multi-Agent-CAD in its own venv and
brings the part back through GaryCAD's inspect + measure + blueprint like any other lane.

MAC is a whole pipeline (planner, architect, coder, repair), not a chat endpoint, so it does
not fit `nim/client.py`'s provider model. It is driven as a subprocess with GaryCAD's own
`nim/mac_driver.py` inside the MAC interpreter. Off unless asked for by name.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess


from . import config, measure

MAC_ROOT = os.path.expanduser(os.environ.get("GARY_MAC_ROOT", "~/Desktop/FORMA/mac"))
MAC_PYTHON = os.path.join(MAC_ROOT, ".venv", "bin", "python")
DEFAULT_MODELS = {
    # Super for every stage: Ultra answered 3 of 4 raw calls with 503 on 2026-09-04 and MAC
    # makes dozens of calls per part. Lightning for the planner would be cheaper; measure first.
    "default": "nvidia/nemotron-3-super-120b-a12b",
}
NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"


def available() -> tuple[bool, str]:
    if not os.path.exists(MAC_PYTHON):
        return False, f"MAC venv missing: {MAC_PYTHON}"
    if not (config.get("NVIDIA_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")):
        return False, "NVIDIA_API_KEY is not set"
    return True, "ready"


def _run_driver(request: str, workdir: str, forma_root: str, models: dict, timeout: int) -> dict:
    """Run mac_driver.py in the MAC venv; return the MAC_RESULT dict plus the raw log."""
    driver = os.path.join(forma_root, "nim", "mac_driver.py")
    env = dict(os.environ)
    env.setdefault("NVIDIA_API_KEY", config.get("NVIDIA_API_KEY", "") or "")
    env.setdefault("DASHSCOPE_API_KEY", env["NVIDIA_API_KEY"])
    env.setdefault("PYTHONUNBUFFERED", "1")
    result = subprocess.run(
        [MAC_PYTHON, driver, request, NIM_BASE_URL, json.dumps(models)],
        capture_output=True, text=True, timeout=timeout, cwd=workdir, env=env,
        stdin=subprocess.DEVNULL,
    )
    log = result.stdout + ("\n" + result.stderr if result.stderr else "")
    # Keep the whole MAC transcript beside its artifacts: a failed run with no log is unfixable.
    with open(os.path.join(workdir, "mac.log"), "w", encoding="utf-8", errors="replace") as f:
        f.write(log)
    m = re.search(r"^MAC_RESULT (\{.*\})\s*$", result.stdout, re.M)
    out = json.loads(m.group(1)) if m else {}
    out["returncode"] = result.returncode
    out["log"] = log[-6000:]
    return out


def generate_via_mac(description: str, project_dir: str, filename: str, forma_root: str,
                     *, model_name: str | None = None, expected: dict | None = None,
                     timeout: int = 1800) -> dict:
    """Same result shape as nim.generate._repair_loop, so every caller treats the lanes alike."""
    try:
        measure.validate_expected(expected)
        from forma_mcp.tools._names import generation_paths
        source_path, step_path = generation_paths(project_dir, filename)
    except ValueError as e:
        return {"ok": False, "errors": [str(e)], "provider": "mac"}
    ok, why = available()
    if not ok:
        return {"ok": False, "errors": [why], "provider": "mac"}
    models = dict(DEFAULT_MODELS)
    if model_name:
        from . import models as _models
        models["default"] = _models.resolve_model_id(model_name, "nvidia") or model_name
    import tempfile
    # Preserve previous runs and never recursively delete a model-derived path. The run dir is
    # named after the part so a project's `_mac-<stem>-*` dirs can be found and swept by hand.
    os.makedirs(project_dir, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix=f"_mac-{os.path.splitext(filename)[0]}-", dir=project_dir)

    try:
        r = _run_driver(description, workdir, forma_root, models, timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "errors": [f"MAC timed out after {timeout} s"], "provider": "mac"}
    if r.get("returncode", 0) != 0 or r.get("error_type") not in (None, "none"):
        return {"ok": False, "errors": [r.get("error_message") or "MAC reported a failed run"],
                "provider": "mac", "last_output": (r.get("log") or "")[-1500:]}
    if not r.get("step") or not os.path.exists(r["step"]):
        tail = (r.get("log") or "")[-1500:]
        return {"ok": False, "errors": ["MAC produced no STEP"], "provider": "mac",
                "last_output": tail, "iterations": r.get("iterations")}

    step_dir = os.path.dirname(step_path)
    os.makedirs(step_dir, exist_ok=True)
    shutil.copy2(r["step"], step_path)
    # MAC writes temp_design_<n>.py beside its STEP; keep the last one as the part's source.
    code = ""
    designs = sorted(glob.glob(os.path.join(workdir, "temp_design_*.py")),
                     key=lambda p: int(re.findall(r"(\d+)", os.path.basename(p))[-1]))
    if designs:
        with open(designs[-1], encoding="utf-8", errors="replace") as fh:
            code = fh.read()
        with open(source_path, "w", encoding="utf-8") as fh:
            fh.write(code)

    from .generate import _run_inspect
    inspection, inspect_err = _run_inspect(step_path)
    measured = measure.measure_step(step_path)
    target = expected or measure.parse_declared(code)
    problem = measure.check_expected(measured, target)
    result = {
        "ok": inspect_err is None and problem is None,
        "code": code,
        "step_path": step_path,
        "inspection": inspection,
        "measured": measured,
        "expected": target or None,
        "assertion": ("fail" if problem else "pass") if target else "none",
        "attempts": r.get("iterations"),
        "provider": "mac",
        "mac_log_tail": (r.get("log") or "")[-1200:],
    }
    if inspect_err:
        result["errors"] = [f"inspection failed: {inspect_err}"]
    elif problem:
        result["errors"] = [problem]
    else:
        from . import corpus
        corpus.record("generate", prompt=description,
                      params={"code": code, "measured": measured, "expected": target or None,
                              "attempts": r.get("iterations"), "model": models["default"], "lane": "mac"},
                      provider="mac", project=os.path.basename(project_dir), forma_root=forma_root)
    return result
