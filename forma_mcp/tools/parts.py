"""GaryCAD MCP -- step.parts catalog tools (12K+ standard CAD parts)."""

import json
import os
import subprocess


def register_parts_tools(server, forma_root):
    script = os.path.join(forma_root, "overlay", "upstream_tools", "download_step_part.py")
    from ._names import data_root, python_bin
    python = python_bin()

    @server.tool()
    def gary_parts_search(
        query: str,
        category: str = "",
        family: str = "",
        standard: str = "",
        limit: int = 10,
    ) -> str:
        """Search the step.parts catalog for standard off-the-shelf CAD parts.

        12K+ parts: screws, bolts, nuts, washers, bearings, standoffs,
        electronics parts, motors, connectors, and other components.

        Args:
            query: Search terms (e.g., 'M3 socket head 12', 'bearing 608zz')
            category: Filter by category (e.g., 'fastener', 'bearing')
            family: Filter by family (e.g., 'socket-head-cap-screw')
            standard: Filter by standard (e.g., 'ISO 4762')
            limit: Max results (default: 10, max: 50)
        """
        if not 1 <= limit <= 50:
            return json.dumps({"ok": False, "error": "limit must be between 1 and 50"})
        cmd = [python, script, query, "--limit", str(limit)]
        if category:
            cmd.extend(["--category", category])
        if family:
            cmd.extend(["--family", family])
        if standard:
            cmd.extend(["--standard", standard])

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30,
            )

            if result.returncode != 0:
                error = result.stderr.strip()
                if "Name or service not known" in error or "not reachable" in error.lower():
                    return json.dumps({
                        "ok": False,
                        "errors": ["step.parts API is currently unavailable. Try again later."],
                    })
                return json.dumps({
                    "ok": False,
                    "errors": [error or result.stdout.strip()],
                })

            try:
                parsed = json.loads(result.stdout)
            except json.JSONDecodeError:
                parsed = {"raw": result.stdout.strip()}

            return json.dumps({"ok": True, "result": parsed})
        except subprocess.TimeoutExpired:
            return json.dumps({
                "ok": False,
                "errors": ["step.parts search timed out (30s)"],
            })
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})

    @server.tool()
    def gary_parts_download(
        query: str = "",
        part_id: str = "",
        out_dir: str = "",
    ) -> str:
        """Download a STEP file from the step.parts catalog.

        Provide either a search query (downloads best match) or a specific part ID.

        Args:
            query: Search query to find and download (e.g., 'M5 hex nut')
            part_id: Specific part ID from a previous search result
            out_dir: Download directory (default: parts/ in the GaryCAD data folder)
        """
        if not query and not part_id:
            return json.dumps({
                "ok": False,
                "errors": ["Provide either 'query' or 'part_id'."],
            })

        cmd = [python, script, "--download"]
        if part_id:
            cmd.extend(["--id", part_id])
        elif query:
            cmd.append(query)
        cmd.extend(["--out-dir", os.path.abspath(out_dir or os.path.join(data_root(forma_root), "parts"))])

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60,
            )

            if result.returncode != 0:
                error = result.stderr.strip()
                if "Name or service not known" in error:
                    return json.dumps({
                        "ok": False,
                        "errors": ["step.parts API is currently unavailable."],
                    })
                return json.dumps({
                    "ok": False,
                    "errors": [error or result.stdout.strip()],
                })

            try:
                parsed = json.loads(result.stdout)
            except json.JSONDecodeError:
                parsed = {"raw": result.stdout.strip()}

            return json.dumps({"ok": True, "result": parsed})
        except subprocess.TimeoutExpired:
            return json.dumps({
                "ok": False,
                "errors": ["step.parts download timed out (60s)"],
            })
        except Exception as e:
            return json.dumps({"ok": False, "errors": [str(e)]})
