"""GaryCAD's command line. With no words after it, the MCP server.

garycad            the MCP server, on stdin and stdout
garycad setup      add GaryCAD to the agent apps on this computer
garycad doctor     say what works and what is missing
"""
import sys

USAGE = __doc__ + "\nforma-mcp setup --help says more about setup.\n"


def main():
    words = sys.argv[1:]
    if not words:
        # First, before any import that could load the CAD kernel: see forma_mcp/stdio.py.
        from .stdio import claim
        channel = claim()
        from .server import serve
        serve(channel)
    elif words[0] == "setup":
        from .setup import main as setup
        raise SystemExit(setup(words[1:]))
    elif words[0] == "doctor":
        from .doctor import main as doctor
        raise SystemExit(doctor(words[1:]))
    elif words[0] in ("-V", "--version"):
        from .place import version
        print(f"garycad {version()}")
    elif words[0] in ("-h", "--help"):
        print(USAGE)
    else:
        print(f"garycad has no command {words[0]!r}.\n\n{USAGE}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
