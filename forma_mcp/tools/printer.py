"""GaryCAD MCP — Printer control tools."""

import json
import os
import sys


def register_printer_tools(server, forma_root):
    printer_dir = os.path.join(forma_root, "overlay", "printer", "scripts")
    if printer_dir not in sys.path:
        sys.path.insert(0, printer_dir)

    def _need_printer():
        if not os.environ.get("PRUSALINK_HOST"):
            raise RuntimeError("no printer set up: set PRUSALINK_HOST (e.g. http://192.168.1.50) and "
                               "PRUSALINK_API_KEY in this server's environment. A STEP or STL needs no printer.")

    def _need_slicer():
        from printer.slicer import find_slicer
        try:
            found = find_slicer()
        except Exception:  # noqa: BLE001 - find_slicer raises when nothing is installed
            found = None
        if not found:
            raise RuntimeError("no printer set up: slicing needs PrusaSlicer on this computer. "
                               "Export an STL or 3MF and slice it in any slicer.")

    @server.tool()
    def gary_printer_status() -> str:
        """Read the state, temperatures and current job of a printer with PrusaLink."""
        try:
            _need_printer()
            from printer.prusalink import status
            result = status()
            return json.dumps({"ok": True, "result": result})
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})

    @server.tool()
    def gary_printer_slice(
        input_path: str,
        material: str = "ASA",
        output_path: str = "",
    ) -> str:
        """Slice an STL/3MF file to gcode with material-matched print profile.

        Args:
            input_path: Absolute path to STL or 3MF file
            material: Material profile name (ASA, PETG, PA-CF, TPU, etc.)
            output_path: Output gcode path (default: same name as input with .gcode)
        """
        try:
            _need_slicer()
            from printer.slicer import slice_file
            result = slice_file(
                input_path,
                output_path=output_path or None,
                material=material,
            )
            return json.dumps({"ok": True, "result": result})
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})

    @server.tool()
    def gary_printer_upload(filepath: str) -> str:
        """Upload a gcode file to a printer with PrusaLink.

        Args:
            filepath: Absolute path to the gcode file
        """
        try:
            _need_printer()
            from printer.prusalink import upload
            result = upload(filepath)
            return json.dumps({"ok": True, "result": result})
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})

    @server.tool()
    def gary_printer_print(filename: str) -> str:
        """Start printing a gcode file already on the printer.

        Args:
            filename: Filename of the gcode on the printer's local storage
        """
        try:
            _need_printer()
            from printer.prusalink import start_print
            result = start_print(filename)
            return json.dumps({"ok": True, "result": result})
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
