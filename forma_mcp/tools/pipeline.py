"""GaryCAD MCP — Full pipeline tool (generate → inspect → blueprint → slice)."""

import json
import os
import sys
import time

from ..warm import WarmError, WarmTimeout, call


def register_pipeline_tools(server, forma_root):

    @server.tool()
    def gary_pipeline(
        project: str,
        filename: str,
        code: str = "",
        description: str = "",
        material: str = "ASA",
        views: str = "front,top,right,iso",
        sheet: str = "A3",
        slice: bool = False,
        timeout_s: int = 120,
    ) -> str:
        """Run the full GaryCAD pipeline: generate STEP → inspect → blueprint → optional slice.

        Provide either 'code' (build123d Python) or 'description' (natural language for NIM).

        Args:
            project: Project name under projects/
            filename: Python source filename (e.g., 'bracket.py')
            code: build123d Python source with gen_step()
            description: Natural language description for NIM code generation
            material: Material for blueprint title block and slicer profile
            views: Blueprint views (comma-separated)
            sheet: Blueprint sheet size
            slice: Also slice to gcode (default: False)
            timeout_s: Seconds the build may take, 10..3600 (default 120). WO-129.
        """
        from .cad import _lint_result, _run_inspect, _timeout_errors, failure_text, measure_file, surface_fields
        from .blueprint import draw_blueprint
        from .render import preview_for

        started = time.time()
        if not 10 <= int(timeout_s) <= 3600:
            return json.dumps({"ok": False,
                               "errors": ["timeout_s must be between 10 and 3600 seconds"]})
        timeout_s = int(timeout_s)
        results = {"steps_completed": [], "steps_failed": [], "paths": {}}

        # --- Generate ---
        try:
            from ._names import data_root, generation_paths, safe_project, source_name
            root = data_root(forma_root)
            project = safe_project(forma_root, project)
            filename = source_name(filename)
            project_dir = os.path.join(root, "projects", project)
            py_path, step_path = generation_paths(project_dir, filename)
        except ValueError as e:
            return json.dumps({"ok": False, "errors": [str(e)], **results})
        os.makedirs(project_dir, exist_ok=True)
        step_dir = os.path.dirname(step_path)
        os.makedirs(step_dir, exist_ok=True)

        actual_code = code
        gen_result = None

        if description and not code:
            try:
                from nim.generate import generate_from_description
                gen_result = generate_from_description(
                    description=description,
                    project_dir=project_dir,
                    filename=filename,
                    forma_root=forma_root,
                    timeout_s=timeout_s,      # WO-137: was not forwarded; the loop used 120
                )
                if not gen_result["ok"]:
                    results["steps_failed"].append({"step": "nim_generate", "errors": gen_result.get("errors", [])})
                    return json.dumps({"ok": False, **results})
                actual_code = gen_result["code"]
            except Exception as e:
                results["steps_failed"].append({"step": "nim_generate", "errors": [str(e)]})
                return json.dumps({"ok": False, **results})

        if not actual_code and gen_result is None:
            return json.dumps({
                "ok": False,
                "errors": ["No code provided and NIM generation not available."],
            })

        with open(py_path, "w") as f:
            f.write(actual_code)

        # WO-124: same bank as gary_generate — a pipeline run is a cycle too.
        from nim import corpus
        entry_path = "description" if (description and not code) else "code"

        def _cycle(**kw):
            try:
                corpus.record_cycle(project=project, filename=filename, code=actual_code,
                                    path=entry_path, elapsed_s=time.time() - started,
                                    forma_root=root, **kw)
            except Exception:  # noqa: BLE001 — capture must never fail a build
                pass

        from nim import measure
        errors = None
        if gen_result is not None:
            if not os.path.isfile(gen_result["step_path"]):
                _cycle(errors=["Generated STEP is missing"])
                return json.dumps({"ok": False, "errors": ["Generated STEP is missing"], **results})
        else:
            try:
                call("forma_mcp.kernel:build_file", py_path, step_path, timeout=timeout_s)
            except WarmTimeout:
                errors = _timeout_errors(timeout_s)
            except WarmError as e:
                errors = [failure_text(e)]
        if errors:
            results["steps_failed"].append({"step": "generate", "errors": errors})
            results["paths"]["source"] = py_path
            _cycle(errors=errors)
            return json.dumps({"ok": False, **results})

        results["steps_completed"].append("generate")
        results["paths"]["source"] = py_path
        results["paths"]["step"] = step_path

        # --- Inspect ---
        inspect = _run_inspect(step_path)
        if "error" in inspect:
            results["steps_failed"].append({"step": "inspect", "errors": [inspect["error"]]})
        else:
            results["steps_completed"].append("inspect")
            results["inspection"] = inspect

        measured = measure_file(step_path)
        target = (gen_result or {}).get("expected") or measure.parse_declared(actual_code)
        if measured and target:
            measured.update(surface_fields(step_path, target))
        problem = measure.check_expected(measured, target)
        assertion = ("fail" if problem else "pass") if target else "none"
        lint_findings = _lint_result(step_path)
        preview = preview_for(step_path)   # WO-130: on every result, pass or fail
        results.update(measured=measured, expected=target or None, assertion=assertion,
                       lint=lint_findings, preview_png=preview)
        if problem:
            results["steps_failed"].append({"step": "measure", "errors": [problem]})
        if results["steps_failed"]:
            _cycle(expected=target or None, measured=measured, assertion=assertion,
                   assertion_detail=problem, lint=lint_findings, preview_png=preview,
                   errors=[e for f in results["steps_failed"] for e in f.get("errors", [])])
            return json.dumps({"ok": False, **results})

        # --- Blueprint ---
        dxf_dir = os.path.join(project_dir, "DXF")
        os.makedirs(dxf_dir, exist_ok=True)
        dxf_name = os.path.splitext(filename)[0] + ".dxf"
        dxf_path = os.path.join(dxf_dir, dxf_name)

        # WO-137: a drawing that runs over is a failed step, like a drawing that errors.
        drawing = draw_blueprint(step_path, dxf_path, views=views, sheet=sheet, material=material,
                                timeout=max(120, timeout_s))
        if drawing["ok"]:
            results["steps_completed"].append("blueprint")
            results["paths"].update(drawing["paths"])
        else:
            results["steps_failed"].append({"step": "blueprint", "errors": drawing["errors"]})

        # --- Slice (optional) ---
        if slice and os.path.exists(step_path):
            try:
                gcode_dir = os.path.join(project_dir, "gcode")
                os.makedirs(gcode_dir, exist_ok=True)
                gcode_name = os.path.splitext(filename)[0] + ".gcode"
                gcode_path = os.path.join(gcode_dir, gcode_name)

                stl_path = os.path.splitext(step_path)[0] + ".stl"
                try:
                    call("forma_mcp.kernel:export_mesh", step_path, stl_path, timeout=60)
                except WarmError as e:
                    results["steps_failed"].append({"step": "slice", "errors": [f"STL export failed: {e}"]})
                else:
                    printer_dir = os.path.join(forma_root, "overlay", "printer", "scripts")
                    if printer_dir not in sys.path:
                        sys.path.insert(0, printer_dir)
                    from printer.slicer import slice_file
                    slice_file(stl_path, output_path=gcode_path, material=material)
                    results["steps_completed"].append("slice")
                    results["paths"]["stl"] = stl_path
                    results["paths"]["gcode"] = gcode_path
            except Exception as e:
                results["steps_failed"].append({"step": "slice", "errors": [str(e)]})

        ok = len(results["steps_failed"]) == 0
        _cycle(expected=target or None, measured=measured, assertion=assertion,
               assertion_detail=problem, lint=lint_findings, preview_png=preview,
               errors=[e for f in results["steps_failed"] for e in f.get("errors", [])])
        return json.dumps({"ok": ok, **results})
