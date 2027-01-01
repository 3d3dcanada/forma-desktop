"""The card gary_look offers to apps that support MCP Apps: the part in 3D, inside the conversation.

The reply of gary_look is the same for every app. Its tool description points at one page, `PAGE`.
An app that knows MCP Apps reads that page, and the page reads the part from `PART`. Others never
ask for either, and show the picture that is in the reply.
"""
from __future__ import annotations

import base64
import json
import os
from functools import partial
from urllib.parse import unquote

PAGE = "ui://forma/look.html"
PART = "ui://forma/part/{project}/{rev}"
STUDIO = "ui://forma/studio/{project}"
META = {"ui": {"resourceUri": PAGE}, "ui/resourceUri": PAGE}      # the second is the name older apps know
LARGEST = 12_000_000        # bytes; a part finer than this is a picture in the card


def register_card(server) -> None:
    import anyio
    from ..warm import call

    @server.resource(PAGE, name="look", title="The part in 3D", mime_type="text/html;profile=mcp-app",
                     description="The page gary_look shows in the conversation",
                     meta={"ui": {"csp": {}, "prefersBorder": True, "availableDisplayModes": ["inline", "fullscreen"]}})
    def page() -> str:
        with open(os.path.join(os.path.dirname(__file__), "look.html"), encoding="utf-8") as stream:
            return stream.read()

    @server.resource(PART, name="part", description="A part for that page to draw", mime_type="application/octet-stream")
    async def part(project: str, rev: str) -> bytes:
        return base64.b64decode(await anyio.to_thread.run_sync(partial(call, "forma_mcp.card.part:packed", unquote(project), int(rev))))

    @server.resource(STUDIO, name="studio", description="Where the studio shows a project, if it runs", mime_type="application/json")
    async def studio(project: str) -> str:
        url = await anyio.to_thread.run_sync(partial(call, "forma_mcp.card.part:studio", unquote(project)))
        return json.dumps({"url": url})
