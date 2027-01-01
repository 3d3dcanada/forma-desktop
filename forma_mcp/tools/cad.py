"""GaryCAD MCP — CAD generation and inspection tools.

Geometry work runs in the warm CAD process (forma_mcp/warm.py), so an OpenCASCADE crash or a part
that never finishes cannot take the MCP server with it.
"""

import json
import os
import time

from ..warm import WarmError, WarmTimeout, call


def _timeout_errors(timeout_s, what="generate"):
    return [f"{what} exceeded {timeout_s} s (timeout_s={timeout_s}); raise timeout_s for big parts"]


def register_cad_tools(server, forma_root):

    @server.tool()
    def gary_generate(
        project: str,
        filename: str,
        code: str = "",
        description: str = "",
        output: str = "",
        provider: str = "",
        model: str = "",
        expected: str = "",
        timeout_s: int = 120,
    ) -> str:
        """Generate a STEP (or an STL) from build123d Python or a natural language description.

        Every result carries `measured` {size:[x,y,z] mm, bbox_min, bbox_max, volume mm3} taken
        from the written STEP. Pass `expected` (JSON: {"bbox":[x,y,z],"volume":v}) computed from
        the spec and the result also carries `assertion` pass/fail with the numbers; on the
        description path a failed assertion is fed back into the repair loop automatically.
        Code that declares `# EXPECTED_BBOX_MM:` / `# EXPECTED_VOLUME_MM3:` lines is held to them.

        Provide either 'code' (build123d Python with gen_step()) or 'description'
        (natural language; routes to the configured codegen provider). When
        Claude has credits, prefer passing 'code' directly. When out of credits,
        pass 'description' to use the NVIDIA NIM cloud key or a local model.
        See gary_provider_status for the active lane.

        Args:
            project: Project name under projects/ (e.g., 'junction-box')
            filename: Python source filename (e.g., 'box.py')
            code: build123d Python source defining gen_step(). Mutually exclusive with description.
            description: Natural language part description for codegen.
            output: Custom STEP output path inside this project (default: projects/<project>/STEP/<filename>.step)
            provider: Override codegen provider (nvidia | ollama | openai-compat). Blank = configured default + fallback.
            model: Override model (NVIDIA name like 'nemotron-ultra', or a local Ollama tag/alias like 'ora-coder').
            expected: JSON target from the spec, e.g. '{"bbox":[80,40,56],"volume":30500.2}'.
                May also carry {"relief":{"face":"+Y","min":2,"max":13,"sd":1.5}} and
                {"min_wall":{"mm":1.6,"around":[x,y,z],"dia":20}} (WO-128). Optional.
            timeout_s: Seconds the build may take, 10..3600 (default 120). The right value is
                the PART's, not the tool's — the mountain takes six minutes and used to be
                impossible. A build that runs over returns ok:false and says so.

        MESH PARTS (WO-129): a source that defines `gen_mesh()` instead of `gen_step()` and
        returns a manifold3d.Manifold or a trimesh.Trimesh is written as a binary STL and
        measured, round-tripped, linted, asserted, rendered and recorded like any other part.
        There is no STEP and no blueprint for a mesh part; the response says so.
        """
        started = time.time()
        if not 10 <= int(timeout_s) <= 3600:
            return json.dumps({"ok": False,
                               "errors": ["timeout_s must be between 10 and 3600 seconds"]})
        timeout_s = int(timeout_s)
        if not code and not description:
            return json.dumps({
                "ok": False,
                "errors": ["Provide either 'code' (build123d Python) or 'description' (natural language for NIM)."],
            })
        exp = None
        from nim import measure
        if expected:
            try:
                exp = json.loads(expected)
                measure.validate_expected(exp)
            except ValueError as e:
                return json.dumps({"ok": False, "errors": [f"invalid expected: {e}"]})
        try:
            from ._names import data_root, generation_paths, safe_project, source_name
            root = data_root(forma_root)
            project = safe_project(forma_root, project)
            filename = source_name(filename)
            project_dir = os.path.join(root, "projects", project)
            py_path, step_path = generation_paths(project_dir, filename,
                                                 os.path.join(root, output) if output else "")
        except ValueError as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
        os.makedirs(project_dir, exist_ok=True)

        # WO-124: every cycle on this path is banked, pass or fail. The code path is the one
        # every agent session uses.
        from nim import corpus
        entry_path = "description" if (description and not code) else "code"

        def _cycle(source_code, **kw):
            try:
                corpus.record_cycle(project=project, filename=filename, code=source_code,
                                    provider=provider or None, path=entry_path,
                                    elapsed_s=time.time() - started, forma_root=root,
                                    **kw)
            except Exception:  # noqa: BLE001 — capture must never fail a build
                pass

        gen_result = None
        if description and not code:
            try:
                from nim.generate import generate_from_description
                gen_result = generate_from_description(
                    description=description,
                    project_dir=project_dir,
                    filename=filename,
                    forma_root=forma_root,
                    model_name=model or None,
                    provider=provider or None,
                    expected=exp,
                    timeout_s=timeout_s,
                )
                if not gen_result["ok"]:
                    return json.dumps(gen_result)
                code = gen_result["code"]
            except ImportError:
                return json.dumps({
                    "ok": False,
                    "errors": ["NIM engine not available. Provide 'code' directly."],
                })
            except Exception as e:
                return json.dumps({
                    "ok": False,
                    "errors": [f"NIM generation failed: {e}"],
                })

        with open(py_path, "w") as f:
            f.write(code)

        step_dir = os.path.dirname(step_path)
        os.makedirs(step_dir, exist_ok=True)

        # WO-129: a part that IS a mesh stays a mesh. No sewing, no STEP, no blueprint.
        from forma_cad import gen_mesh as gen_mesh_mod
        if gen_mesh_mod.is_mesh_source(code):
            stl_path = os.path.splitext(step_path)[0] + ".stl"
            try:
                facts, err = call("forma_mcp.kernel:build_mesh", py_path, stl_path, timeout=timeout_s), ""
            except WarmTimeout:
                facts, err = None, _timeout_errors(timeout_s, "gen_mesh")[0]
            except WarmError as e:
                facts, err = None, failure_text(e)
            if facts is None:
                _cycle(code, errors=[err])
                return json.dumps({"ok": False, "errors": [err],
                                   "paths": {"source": py_path}})
            measured = {k: facts[k] for k in ("size", "bbox_min", "bbox_max", "volume")}
            target = exp or measure.parse_declared(code)
            if target:
                measured.update(surface_fields(stl_path, target))
            problem = measure.check_expected(measured, target)
            assertion = ("fail" if problem else "pass") if target else "none"
            lint_findings = _lint_result(stl_path)
            from .render import preview_for
            preview = preview_for(stl_path)
            broken = (facts.get("round_trip") or {}).get("broken_faces", 0)
            errors = [problem] if problem else []
            if broken:
                errors.append(
                    f"the mesh did not survive the STL round trip: {broken} broken faces "
                    f"in bbox {(facts.get('round_trip') or {}).get('broken_bbox')}")
            _cycle(code, expected=target or None, measured=measured, assertion=assertion,
                   assertion_detail=problem, errors=errors, lint=lint_findings,
                   preview_png=preview)
            return json.dumps({
                "ok": not errors,
                "result": {
                    "kind": "mesh",
                    "mesh": {k: facts[k] for k in
                             ("triangles", "watertight", "islands", "area", "round_trip")},
                    "measured": measured,
                    "expected": target or None,
                    "assertion": assertion,
                    "assertion_detail": problem,
                    "lint": lint_findings,
                    "preview_png": preview,
                    "note": ("this is a mesh part: it is an STL, not a B-rep, so there is no "
                             "STEP and no blueprint for it. It is measured, round-tripped, "
                             "linted and asserted like any other part."),
                },
                "errors": errors,
                "paths": {"source": py_path, "stl": stl_path},
            })

        printed = ""
        if gen_result is not None:
            generated_step = gen_result["step_path"]
            if not os.path.isfile(generated_step):
                _cycle(code, errors=["Generated STEP is missing"])
                return json.dumps({"ok": False, "errors": ["Generated STEP is missing"]})
            if os.path.abspath(generated_step) != os.path.abspath(step_path):
                import shutil
                shutil.copy2(generated_step, step_path)
        else:
            try:
                printed = call("forma_mcp.kernel:build_file", py_path, step_path, timeout=timeout_s)["printed"]
            except WarmTimeout:
                errors = _timeout_errors(timeout_s)
            except WarmError as e:
                errors = [failure_text(e)]
            else:
                errors = None
            if errors:
                _cycle(code, errors=errors)
                return json.dumps({"ok": False, "errors": errors, "paths": {"source": py_path}})

        inspect_result = _run_inspect(step_path)

        # Measure the written part and hold it to the target (the caller's `expected`, else the
        # EXPECTED_ lines in the code). On this path there is no model to loop, so the numbers
        # and the verdict go back to the caller, who is the model.
        from nim import measure
        measured = measure_file(step_path)
        target = exp or (gen_result or {}).get("expected") or measure.parse_declared(code)
        # WO-128: relief and wall are measured only when the target asks for them, by the same
        # function the build uses, so gate and build can never disagree.
        if measured and target:
            measured.update(surface_fields(step_path, target))
        problem = measure.check_expected(measured, target)
        assertion = ("fail" if problem else "pass") if target else "none"
        lint_findings = _lint_result(step_path)
        # WO-130: the picture goes on EVERY result, pass or fail — the picture of a failure is
        # the one worth having. It is best-effort.
        from .render import preview_for
        preview = preview_for(step_path)

        response = {
            "ok": problem is None and "error" not in inspect_result,
            "result": {
                "step_output": printed or f"built {step_path}",
                "inspection": inspect_result,
                "measured": measured,
                "expected": target or None,
                "assertion": assertion,
                "assertion_detail": problem,
                "lint": lint_findings,
                "preview_png": preview,
            },
            "paths": {
                "source": py_path,
                "step": step_path,
            },
        }

        if not response["ok"]:
            response["errors"] = [problem or inspect_result["error"]]
            _cycle(code, expected=target or None, measured=measured, assertion=assertion,
                   assertion_detail=problem, errors=response["errors"], lint=lint_findings,
                   preview_png=preview)
            return json.dumps(response)

        # WO-118: every finished part gets its drawing the moment it exists. Blueprint-first
        # is the rule here and the loop enforces it now instead of relying on the caller
        # to remember. A drawing failure is reported, never allowed to fail the generate.
        from .blueprint import draw_blueprint
        bp_dir = os.path.join(project_dir, "blueprints")
        bp_dxf = os.path.join(bp_dir, os.path.splitext(filename)[0] + ".dxf")
        bp = draw_blueprint(step_path, bp_dxf)
        if bp.get("ok"):
            response["paths"]["blueprint_dxf"] = bp["paths"].get("dxf")
            if bp["paths"].get("pdf"):
                response["paths"]["blueprint_pdf"] = bp["paths"]["pdf"]
        else:
            response["result"]["blueprint_error"] = (bp.get("errors") or ["unknown"])[0]
        _cycle(code, expected=target or None, measured=measured, assertion=assertion,
               assertion_detail=None, errors=[], lint=lint_findings, preview_png=preview)
        return json.dumps(response)

    @server.tool()
    def gary_inspect(step_path: str) -> str:
        """Run geometric inspection on a STEP file, or the mesh facts for an STL.

        For a STEP: facts (bounding box, volume, area, face/edge counts) and reference planes.
        For a mesh (.stl/.3mf/.obj/.ply/.glb, WO-129): size, bbox, volume, area, triangles,
        watertight and island count — a mesh part has no faces to reference, and saying so is
        better than refusing to look at it.

        Args:
            step_path: Absolute path to the STEP or mesh file
        """
        if not os.path.exists(step_path):
            return json.dumps({
                "ok": False,
                "errors": [f"file not found: {step_path}"],
            })

        if os.path.splitext(step_path)[1].lower() in (".stl", ".3mf", ".obj", ".ply", ".glb"):
            facts = _mesh_facts(step_path)
            return json.dumps({"ok": "error" not in facts,
                               "errors": [facts["error"]] if "error" in facts else [],
                               "result": facts, "paths": {"mesh": step_path}})

        result = _run_inspect(step_path)

        if "error" in result:
            return json.dumps({
                "ok": False,
                "errors": [result["error"]],
                "paths": {"step": step_path},
            })

        return json.dumps({
            "ok": True,
            "result": result,
            "paths": {"step": step_path},
        })

    @server.tool()
    def gary_inspect_diff(
        left_step: str,
        right_step: str,
    ) -> str:
        """Compare two STEP files and report geometric differences.

        Returns topology changes, face/edge count deltas, bounding box changes,
        and size differences.

        Args:
            left_step: Absolute path to the first (before) STEP file
            right_step: Absolute path to the second (after) STEP file
        """
        for path, label in [(left_step, "left"), (right_step, "right")]:
            if not os.path.exists(path):
                return json.dumps({
                    "ok": False,
                    "errors": [f"{label} STEP file not found: {path}"],
                })

        try:
            result = call("forma_mcp.kernel:diff", left_step, right_step, timeout=60)
        except WarmTimeout:
            return json.dumps({"ok": False, "errors": ["Diff timed out (60s)"]})
        except WarmError as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
        return json.dumps({"ok": True, "result": result, "paths": {"left": left_step, "right": right_step}})


def failure_text(error: WarmError) -> str:
    """The reason a build failed, with the line of code and the usual fix when they are known."""
    detail = error.detail
    text = str(error)
    if detail.get("source"):
        text += f" [{detail['source']}]"
    if detail.get("hint"):
        text += f" Hint: {detail['hint']}"
    return text


def measure_file(path):
    """Size and volume of a file, or None when it cannot be measured (never reported as a pass)."""
    try:
        return call("forma_mcp.kernel:measure", path, timeout=120)
    except WarmError:
        return None


def surface_fields(path, target):
    want = {key: target[key] for key in ("relief", "min_wall") if key in (target or {})}
    if not want:
        return {}
    try:
        return call("forma_mcp.kernel:measure_fields", path, want, timeout=180)
    except WarmError as e:
        return {"error": f"field measurement failed: {e}"}


def _mesh_facts(path):
    """What a mesh part can honestly say about itself (WO-129)."""
    try:
        return call("forma_mcp.kernel:mesh_facts", path)
    except WarmError as e:
        return {"error": str(e)}


def _lint_result(step_path, samples: int = 800):
    """WO-126: every generated part is linted and the findings ride on the result and into the
    corpus row. `floor=None` because a generated part's own frame is the caller's business;
    `gary_lint` is where a deck plane is declared. Best-effort: a lint failure is a note."""
    try:
        return call("forma_cad.lint:lint_file", step_path, floor=None, samples=samples)["findings"]
    except WarmError as e:
        return [{"kind": "lint_error", "note": str(e)}]


def _run_inspect(step_path):
    try:
        return call("forma_mcp.kernel:inspect", os.path.abspath(step_path), timeout=60)
    except WarmTimeout:
        return {"error": "Inspection timed out (60s)"}
    except WarmError as e:
        return {"error": str(e)}
