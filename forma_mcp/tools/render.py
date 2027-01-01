"""GaryCAD MCP -- pictures of a STEP or mesh file (WO-130).

Every build result carries a picture, pass or fail: the picture of a failure is the one worth
having. The drawing itself is forma_mcp/picture.py, in the warm CAD process.
"""

import json
import os

from ..warm import WarmError, call

# Old render presets -> display modes of forma_mcp.picture.
_DISPLAY_MAP = {
    "solid": "solid",
    "technical": "hidden_edges",
    "clay": "rendered",
    "component": "rendered",
    "xray": "transparent",
    "silhouette": "wireframe",
}

MODEL_EXTS = (".step", ".stp", ".stl", ".3mf", ".glb")


def preview_for(model_path):
    """The four-sided picture that rides on every generate result. Best-effort by design."""
    try:
        return call("forma_mcp.picture:render_file", model_path,
                    os.path.splitext(model_path)[0] + ".sheet.png", views="sheet")["png"]
    except WarmError:
        return None


def register_render_tools(server, forma_root):
    @server.tool()
    def gary_render(
        step_path: str,
        output_path: str = "",
        camera: str = "iso",
        preset: str = "solid",
        appearance: str = "workbench",
        views: str = "iso",
    ) -> str:
        """Render a PNG of a model. Looking takes about a second — look after every build.

        Takes a STEP (.step/.stp) **or a mesh** (.stl/.3mf/.glb): the vendored snapshot
        pipeline reads all of them.

        Args:
            step_path: Absolute path to the model (.step, .stp, .stl, .3mf, .glb)
            output_path: Output PNG path (default: same dir/stem as the model, with .png or .sheet.png)
            camera: Camera preset (iso, front, top, right, left, back, bottom) or an
                "azimuth:elevation" pair. Ignored when views="sheet".
            preset: Render style (solid, technical, clay, component, xray, silhouette).
            appearance: workbench/light (light background) or dark.
            views: "iso" for one image, or "sheet" for iso + front + right + top composited
                into a single PNG — one look that answers the question.
        """
        if not os.path.exists(step_path):
            return json.dumps({
                "ok": False,
                "errors": [f"model not found: {step_path} "
                           f"(expected a {'/'.join(MODEL_EXTS)} file)"],
            })

        if preset not in _DISPLAY_MAP or appearance not in ("workbench", "light", "dark") or views not in ("iso", "sheet"):
            return json.dumps({"ok": False, "errors": [
                f"preset must be one of {', '.join(_DISPLAY_MAP)}; appearance workbench, light or dark; views iso or sheet"]})
        target = output_path or os.path.splitext(step_path)[0] + (".sheet.png" if views == "sheet" else ".png")
        try:
            out = call("forma_mcp.picture:render_file", step_path, os.path.abspath(target), views=views,
                       camera=camera, display=_DISPLAY_MAP[preset], dark=appearance == "dark", timeout=120)
        except WarmError as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
        return json.dumps({"ok": True, "result": out, "paths": {"png": out["png"], "model": step_path}})
