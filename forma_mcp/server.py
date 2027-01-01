"""GaryCAD MCP Server — FastMCP setup with stdio transport."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mcp.server.fastmcp import FastMCP

from .place import version

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))     # through links: agents may start it from the data folder
PROFILES = ("core", "full")

INSTRUCTIONS = {
    "core": (
        "GaryCAD makes real CAD parts (STEP, STL, 3MF, drawings) on this computer from build123d Python. No account or key is needed. "
        "Units are mm, Z is up. Work like this: gary_open a project; gary_run small steps, sizes in named variables at the top, with "
        "`expected` holding the size, holes and volume you were asked for; read the numbers and the picture after every step; gary_look "
        "with label or cut to see inside or to get ids for gary_edit; gary_check before you say it is done; gary_export the files. "
        "Use gary_find for screws, nuts, bearings, gears and snaps instead of modelling them. "
        "A part is right when it measures right, not when the code ran."
    ),
    "full": (
        "GaryCAD makes and checks real CAD parts (STEP, STL, DXF and PDF drawings) on this computer, from build123d Python or shape by shape. "
        "Units are mm, Z is up. Give gary_generate the size and volume you expect and act on `assertion`. The model-provider and printer "
        "tools are optional and work only when they are set up; nothing else needs a key."
    ),
}


def profile() -> str:
    """core (eight tools) unless GARY_MCP_PROFILE says full. The installed desktop app ships this
    package in a folder called app; agents set up on it keep the 27 tools they know."""
    chosen = os.environ.get("GARY_MCP_PROFILE", "").strip().lower()
    if chosen:
        if chosen not in PROFILES:
            raise SystemExit(f"GARY_MCP_PROFILE must be core or full, not {chosen!r}")
        return chosen
    return "full" if os.path.basename(APP_ROOT) == "app" else "core"


def _answer_to_old_names(tools) -> None:
    """People's rules and scripts still say forma_run. For one more version that calls gary_run; the list shows only the new name."""
    get = tools.get_tool
    tools.get_tool = lambda name: get(name) or get(re.sub("^forma_", "gary_", name))


def build_server(which: str) -> FastMCP:
    made = FastMCP("garycad", instructions=INSTRUCTIONS[which])
    made._mcp_server.version = version()        # else a client is told the version of the mcp library
    _answer_to_old_names(made._tool_manager)
    if which == "core":
        from .tools.core import register_core_tools
        register_core_tools(made)
        from .card import register_card
        register_card(made)
        return made
    from .contract import ContractServer
    from .tools.cad import register_cad_tools
    from .tools.blueprint import register_blueprint_tools
    from .tools.lint import register_lint_tools
    from .tools.dfm import register_dfm_tools
    from .tools.lookup import register_lookup_tools
    from .tools.printer import register_printer_tools
    from .tools.project import register_project_tools
    from .tools.pipeline import register_pipeline_tools
    from .tools.render import register_render_tools
    from .tools.parts import register_parts_tools
    from .tools.provider import register_provider_tools
    from .tools.scene import register_scene_tools
    tools = ContractServer(made)
    if os.path.isdir(os.path.join(GARY_ROOT, "domains", "marine", "data")):      # an app or a checkout without it still starts
        register_lookup_tools(tools, GARY_ROOT)
    for register in (register_printer_tools, register_cad_tools, register_blueprint_tools,
                     register_project_tools, register_pipeline_tools, register_render_tools, register_parts_tools,
                     register_provider_tools, register_scene_tools, register_lint_tools, register_dfm_tools):
        register(tools, GARY_ROOT)
    return made


def __getattr__(name):
    """`forma_mcp.server.server` is the full set, for the parity checks in forma_cad."""
    if name == "server":
        globals()["server"] = build_server("full")
        return globals()["server"]
    raise AttributeError(name)


def serve(channel):
    """Speak MCP over the private streams that forma_mcp.stdio.claim() returned."""
    import anyio
    from mcp.server.stdio import stdio_server
    from .contract import off_the_loop
    from .warm import WarmError, warm
    server = build_server(profile())

    for tool in server._tool_manager.list_tools():
        tool.fn, tool.is_async = off_the_loop(tool.fn), True

    async def run():
        async with stdio_server(anyio.wrap_file(channel.reader), anyio.wrap_file(channel.writer)) as streams:
            low = server._mcp_server
            await low.run(*streams, low.create_initialization_options())

    try:
        warm.start()        # returns at once; the kernel loads while the client says hello
    except WarmError:
        pass                # the first tool call reports it
    try:
        anyio.run(run)
    finally:
        warm.close()
