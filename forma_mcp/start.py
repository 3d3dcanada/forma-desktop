"""Starts the server of a clone from any folder: `python <clone>/forma_mcp/start.py`."""
import os
import sys

sys.path[0] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from forma_mcp.__main__ import main  # noqa: E402

main()
