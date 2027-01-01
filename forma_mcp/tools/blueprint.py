"""GaryCAD MCP — Blueprint/engineering drawing tools."""

import json
import os

from ..warm import WarmError, WarmTimeout, call


def draw_blueprint(step_path, output_dxf, *, views="front,top,right,iso",
                  sheet="A3", material="ASA", title="", section="", pdf=True, timeout=120) -> dict:
    """Run the overlay blueprint package on a STEP and return {ok, paths, output|errors}.
    Shared by the gary_blueprint tool and by gary_generate, which draws every part it
    finishes (WO-118: blueprint-first is a step of the loop, not a habit)."""
    if not os.path.exists(step_path):
        return {"ok": False, "errors": [f"STEP file not found: {step_path}"]}
    if not output_dxf:
        output_dxf = os.path.splitext(step_path)[0] + ".dxf"
    os.makedirs(os.path.dirname(os.path.abspath(output_dxf)), exist_ok=True)
    cmd = [step_path, "-o", output_dxf, "--views", views, "--sheet", sheet, "--material", material]
    if title:
        cmd.extend(["--title", title])
    if section:
        cmd.extend(["--section", section])
    if pdf:
        cmd.append("--pdf")
    try:
        printed = call("forma_mcp.kernel:blueprint", cmd, timeout=timeout)
    except WarmTimeout:
        return {"ok": False, "errors": [f"Blueprint generation timed out ({timeout}s)"]}
    except WarmError as e:
        return {"ok": False, "errors": [str(e)]}
    paths = {"dxf": output_dxf}
    if pdf:
        pdf_path = os.path.splitext(output_dxf)[0] + ".pdf"
        if os.path.exists(pdf_path):
            paths["pdf"] = pdf_path
    return {"ok": True, "result": {"output": printed}, "paths": paths}


def register_blueprint_tools(server, forma_root):
    @server.tool()
    def gary_blueprint(
        step_path: str,
        output_dxf: str = "",
        views: str = "front,top,right,iso",
        sheet: str = "A3",
        material: str = "ASA",
        title: str = "",
        section: str = "",
        pdf: bool = True,
    ) -> str:
        """Generate an ASME engineering drawing (DXF + optional PDF) from a STEP file.

        Args:
            step_path: Absolute path to the STEP file
            output_dxf: Output DXF path (default: same dir as STEP, .dxf extension)
            views: Comma-separated views (front, top, right, left, back, iso)
            sheet: Sheet size (A4, A3, A2, A1, A0)
            material: Material name for title block
            title: Drawing title (default: derived from filename)
            section: Section plane spec (e.g., 'z=10')
            pdf: Also export PDF (default: True)
        """
        try:
            return json.dumps(draw_blueprint(
                step_path, output_dxf, views=views, sheet=sheet,
                material=material, title=title, section=section, pdf=pdf,
            ))
        except Exception as e:
            return json.dumps({
                "ok": False,
                "errors": [str(e)],
            })
