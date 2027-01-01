"""The core profile: eight tools that cover the whole job, and cost little to have loaded.

The work is in forma_mcp/shop.py, in the warm CAD process. This file is what an agent reads.
"""
from __future__ import annotations

import base64
import json
from typing import Annotated, Any, Literal

from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from .. import card
from ..warm import WarmCrashed, WarmError, WarmTimeout, call

Project = Annotated[str, Field(description="Project name")]
Page = Annotated[int, Field(ge=1)]
Body = Annotated[str, Field(description="Body name or id; needed only when there are several")]

LOOKS = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
CHANGES = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
REPLACES = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)


_seen: dict[str, dict] = {}        # project -> the document as this agent last heard of it


def reply_text(reply: dict) -> str:
    return json.dumps(reply, ensure_ascii=False, separators=(",", ":"))


def answer(tool: str, timeout: float = 120, **arguments) -> CallToolResult:
    """Ask the warm process and put its words and pictures into one result."""
    project = arguments.get("project")
    try:
        out = call("forma_mcp.shop:answer", tool, arguments, _seen.get(project), timeout=timeout)
        reply, pictures = out["reply"], out["pictures"]
        if project and out["seen"]:
            _seen[project] = out["seen"]
    except WarmTimeout:
        pictures, reply = [], {"ok": False, "error": f"stopped after {timeout:g} s", "kept": "Nothing changed.",
                               "hint": "Look for a loop that never ends, or many repeated features; put holes in one GridLocations. "
                                       "Raise timeout_s only when the work is known to be long."}
    except WarmError as error:
        pictures, reply = [], {"ok": False, "error": str(error), "kept": "Nothing changed."}
        if isinstance(error, WarmCrashed):
            reply["hint"] = "Try a simpler step."
    content: list = []
    if pictures:
        reply = {**reply, "picture": pictures[0] if len(pictures) == 1 else pictures}
    content.append(TextContent(type="text", text=reply_text(reply)))
    for path in pictures:
        with open(path, "rb") as stream:
            content.append(ImageContent(type="image", mimeType="image/png", data=base64.b64encode(stream.read()).decode()))
    return CallToolResult(content=content, isError=not reply["ok"])


def register_core_tools(server):
    def tool(title, annotations, meta=None):
        return server.tool(title=title, annotations=annotations, meta=meta, structured_output=False)

    @tool("Open a project", CHANGES)
    def gary_open(project: Annotated[str, Field(description="Empty lists all projects; a new name makes one")] = "",
                   show: Annotated[str, Field(description='"code": the build123d script. "steps": how every part is made, drawn ones too')] = "",
                   page: Page = 1) -> CallToolResult:
        """Open or make a CAD project: its bodies, sizes, spec and a picture. Start here."""
        return answer("open", project=project, show=show, page=page)

    @tool("Build with code", CHANGES)
    def gary_run(
        project: Project,
        code: Annotated[str, Field(description="build123d Python, mm, Z up")] = "",
        bodies: Annotated[str, Field(description='Variables to keep as bodies, e.g. "base,lid". Default: `part`')] = "",
        expected: Annotated[dict[str, Any] | None, Field(description=(
            'Saved spec, checked on every run: {"size":[x,y,z],"volume":n,"solids":1,"holes":[{"diameter":3,"count":4}],"wall_min":1.6}; '
            "null drops an item; with several bodies, one per name"))] = None,
        snapshot: Annotated[str, Field(description="Name this result, to return to it")] = "",
        restore: Annotated[str, Field(description="Go back to a snapshot or version first")] = "",
        timeout_s: Annotated[int, Field(ge=1, le=3600)] = 120,
    ) -> CallToolResult:
        """Run one step of build123d code and see the part. Names stay between calls, so add one feature at a time:
        `part = Box(60, 40, 5)`, then `part -= Pos(20, 0, 0) * Cylinder(3, 10)`. Put sizes in named variables first.
        A step that fails, breaks the spec or splits the part is refused and the last good part stays."""
        return answer("run", timeout_s, project=project, code=code, bodies=bodies, expected=expected, snapshot=snapshot, restore=restore)

    @tool("Edit a face, edge or feature", REPLACES)
    def gary_edit(
        project: Project,
        op: Literal["feature.add", "feature.update", "feature.delete", "script.set", "body.add", "body.update", "body.delete", "body.combine", "body.split", "steps"],
        args: Annotated[dict[str, Any] | None, Field(description=(
            '{"type":"fillet","params":{"size":2},"target":["e3","e4"]}; script.set {"dimension":"wall","value":3}; body.add {"file":path}; steps {"steps":[{"do":"add","type":"hole","params":{"diameter":5},"on":["f3"]}]}, for drawn parts and files'))] = None,
        body: Body = "",
        expected: Annotated[dict[str, Any] | None, Field(description="New numbers for the spec, as in gary_run, when the edit changes them")] = None,
        label: Annotated[str, Field(description="Short words for the history")] = "",
    ) -> CallToolResult:
        """Make one edit without code: fillet, chamfer, push or pull a face, shell, add and cut shapes, or change a named size.
        Targets are ids from gary_look. gary_find explains any op, tool or shape."""
        return answer("edit", project=project, op=op, body=body, args=args, expected=expected, label=label)

    @tool("Look at the part", LOOKS, card.META)
    def gary_look(
        project: Project,
        body: Body = "",
        view: Annotated[str, Field(description='sheet (four sides), iso, front, back, left, right, top, bottom, or "azimuth:elevation"')] = "sheet",
        label: Annotated[Literal["", "faces", "edges", "holes"], Field(description="Write the ids gary_edit takes")] = "",
        cut: Annotated[str, Field(description='Cut open, e.g. "x=0"')] = "",
        zoom: Annotated[str, Field(description='Face or edge id, or "x,y,z"')] = "",
        compare: Annotated[str, Field(description='Version, snapshot or "refused", side by side with now')] = "",
    ) -> CallToolResult:
        """A picture of the part."""
        return answer("look", project=project, body=body, view=view, label=label, cut=cut, zoom=zoom, compare=compare)

    @tool("Check the part", LOOKS)
    def gary_check(project: Project, body: Body = "",
                    kinds: Annotated[str, Field(description="Any of sizes, spec, walls, overhang, fit. Default: all")] = "") -> CallToolResult:
        """Measure it against the spec, find thin walls and overhangs for printing, and overlaps or gaps between bodies."""
        return answer("check", project=project, body=body, kinds=kinds)

    @tool("Find shapes, hardware and parts", LOOKS)
    def gary_find(query: Annotated[str, Field(description='e.g. "M6 socket head cap screw 20 long", "o-ring", "fillet"')] = "",
                   name: Annotated[str, Field(description="One result, for its details and how to use it")] = "",
                   page: Page = 1) -> CallToolResult:
        """Search edit tools, shapes, ISO hardware, gears and snaps, material and marine data, and 2,300 ready parts."""
        return answer("find", query=query, name=name, page=page)

    @tool("Versions", CHANGES)
    def gary_history(project: Project,
                      do: Literal["list", "undo", "redo", "goto", "compare"] = "list",
                      version: Annotated[str, Field(description="Number or snapshot name, for goto and compare")] = "",
                      page: Page = 1) -> CallToolResult:
        """List versions, step back or forward, or compare one with now. No version is ever lost."""
        return answer("history", project=project, do=do, version=version, page=page)

    @tool("Export files", CHANGES)
    def gary_export(project: Project,
                     formats: Annotated[str, Field(description="Any of step, stl, 3mf, glb, drawing (DXF and PDF), quote (STL, STEP and the page where 3D3D prints it)")] = "step",
                     body: Body = "",
                     folder: Annotated[str, Field(description="Full path; default is the project's exports folder")] = "") -> CallToolResult:
        """Write files to use elsewhere."""
        return answer("export", project=project, formats=formats, body=body, folder=folder)
