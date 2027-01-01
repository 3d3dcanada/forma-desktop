#!/usr/bin/env python3
"""Call every GaryCAD MCP tool once, the way an outside user's client would.

A scripted stdio client, an empty data folder, no studio, no service, no model. Every tool gets a
valid small input and must answer ok, or with a clear reason that it is allowed to give (a printer
that is not set up, a catalogue that cannot be reached). Anything else fails the run, and so does
one line on the server's stdout that is not JSON-RPC.

Run: .venv/bin/python scripts/mcp_smoke.py [--profile core|full] [--command "uvx garycad"]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forma_mcp.stdio_client import StdioClient, payload_of, text_of  # noqa: E402

PLATE = """from build123d import *

def gen_step():
    with BuildPart() as p:
        Box(60, 40, 6)
        with GridLocations(40, 20, 2, 2):
            Hole(2.5)
    return p.part
"""
NO_PRINTER = "no printer set up"
OFFLINE = ("unavailable", "not reachable", "timed out", "forbidden", "urlopen", "tunnel", "resolve")


def full_calls(data: Path):
    """(tool, arguments, reasons that count as a clear refusal). Paths follow from the first
    build, so they also prove where files are written."""
    step = str(data / "projects/smoke/STEP/plate.step")
    stl = str(data / "wedge.stl")
    corners = {"a": "0 0 0", "b": "20 0 0", "c": "0 20 0", "d": "0 0 10"}
    (data / "wedge.stl").write_text("solid wedge\n" + "".join(
        "facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {corners[c]}\n" for c in face) + "endloop\nendfacet\n"
        for face in ("acb", "abd", "bcd", "cad")) + "endsolid wedge\n")
    return [
        ("gary_project_create", {"name": "smoke"}, ()),
        ("gary_generate", {"project": "smoke", "filename": "plate", "code": PLATE,
                            "expected": '{"bbox":[60,40,6]}'}, ()),
        ("gary_project_list", {}, ()),
        ("gary_inspect", {"step_path": step}, ()),
        ("gary_inspect_diff", {"left_step": step, "right_step": step}, ()),
        ("gary_blueprint", {"step_path": step}, ()),
        ("gary_lint", {"path": step}, ()),
        ("gary_min_wall", {"path": step}, ()),
        ("gary_dfm", {"path": step}, ()),
        ("gary_render", {"step_path": step, "views": "sheet"}, ()),
        ("gary_pipeline", {"project": "smoke", "filename": "again.py", "code": PLATE}, ()),
        ("gary_lookup", {"category": "fastener", "query": "M5"}, ()),
        ("gary_parts_search", {"query": "M3 socket head 12", "limit": 2}, OFFLINE),
        ("gary_parts_download", {"query": "M5 hex nut", "out_dir": str(data / "parts")}, OFFLINE),
        ("gary_provider_status", {}, ()),
        ("gary_set_key", {"name": "GARY_MODEL", "value": "smoke"}, ()),
        ("gary_scene_types", {}, ()),
        ("gary_scene_add", {"project": "scene", "type": "box", "params": '{"size":[60,40,10]}'}, ()),
        ("gary_scene_add", {"project": "scene", "type": "cylinder", "mode": "cut",
                             "params": '{"radius":3,"height":30}'}, ()),
        ("gary_scene_update", {"project": "scene", "feature_id": "cylinder_002",
                                "params": '{"radius":4}'}, ()),
        ("gary_scene_state", {"project": "scene"}, ()),
        ("gary_scene_undo", {"project": "scene"}, ()),
        ("gary_scene_redo", {"project": "scene"}, ()),
        ("gary_scene_delete", {"project": "scene", "feature_id": "cylinder_002"}, ()),
        ("gary_printer_status", {}, (NO_PRINTER,)),
        ("gary_printer_slice", {"input_path": stl}, (NO_PRINTER,)),
        ("gary_printer_upload", {"filepath": str(data / "x.gcode")}, (NO_PRINTER,)),
        ("gary_printer_print", {"filename": "x.gcode"}, (NO_PRINTER,)),
    ]


def core_calls(data: Path):
    code = "L, W, T = 60, 40, 6\npart = Box(L, W, T)"
    holes = "part -= [Pos(x, y, 0) * Cylinder(2.5, 20) for x in (-20, 20) for y in (-10, 10)]"
    fillet = {"type": "fillet", "params": {"size": 1}, "target": "f6"}
    spec = {"size": [60, 40, 6], "holes": [{"diameter": 5, "count": 4}], "solids": 1}
    return [
        ("gary_open", {}, ()),
        ("gary_open", {"project": "smoke"}, ()),
        ("gary_run", {"project": "smoke", "code": code, "expected": spec, "snapshot": "plain"}, ()),
        ("gary_run", {"project": "smoke", "code": holes}, ()),
        ("gary_run", {"project": "smoke", "code": "part += Pos(90, 0, 0) * Box(5, 5, 5)"}, ("separate solids",)),
        ("gary_edit", {"project": "smoke", "op": "feature.add", "args": fillet}, ()),
        ("gary_look", {"project": "smoke", "label": "faces"}, ()),
        ("gary_look", {"project": "smoke", "compare": "plain"}, ()),
        ("gary_check", {"project": "smoke"}, ()),
        ("gary_find", {"query": "M6 socket head cap screw 20 long"}, ()),
        ("gary_find", {"name": "tool:fillet"}, ()),
        ("gary_history", {"project": "smoke"}, ()),
        ("gary_history", {"project": "smoke", "do": "undo"}, ()),
        ("gary_export", {"project": "smoke", "formats": "step,stl,3mf,glb,drawing"}, ()),
        ("gary_open", {"project": "smoke", "show": "code"}, ()),
    ]


def missing_paths(value) -> list[str]:
    """Paths in a reply that do not open. Every path must be absolute and exist."""
    bad = []
    named = {**(value.get("paths") or {}), **{k: value[k] for k in ("step", "picture", "script") if k in value}}
    named |= {f"file {i}": f["path"] for i, f in enumerate(value.get("files") or []) if isinstance(f, dict)}
    for key, path in named.items():
        if isinstance(path, str) and not (os.path.isabs(path) and os.path.exists(path)):
            bad.append(f"{key}={path}")
    return bad


def run(calls, client, *, say=print) -> list[str]:
    failures, called = [], set()
    for name, arguments, allowed in calls:
        called.add(name)
        started = time.time()
        result = client.call(name, arguments)
        elapsed = time.time() - started
        text, payload = text_of(result), payload_of(result)
        ok = not result.get("isError") and payload.get("ok", True)
        if ok:
            bad = missing_paths(payload)
            verdict = "ok" if not bad else "FAIL paths do not open: " + ", ".join(bad)
        else:
            reason = str(payload.get("error") or text)
            clear = any(word in reason.lower() for word in allowed)
            verdict = ("reason: " if clear else "FAIL ") + reason[:200]
        if verdict.startswith("FAIL"):
            failures.append(f"{name}: {verdict}")
        say(f"{elapsed:6.1f}s {len(text):6d}ch {name:22s} {verdict}")
    unseen = {tool["name"] for tool in client.tools()} - called
    failures += [f"{name}: not covered by the smoke run" for name in sorted(unseen)]
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--profile", default="full", choices=("core", "full"))
    parser.add_argument("--command", help="how to start the server (default: this checkout)")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="garycad-smoke-") as tmp:
        data = Path(tmp).resolve()
        env = {"GARY_DATA_DIR": str(data), "GARY_MCP_PROFILE": options.profile,
               "XDG_CONFIG_HOME": str(data / "config"), "HOME": str(data),
               "GARY_SERVICE_URL": "http://127.0.0.1:9", "PRUSALINK_HOST": "", "PRUSALINK_API_KEY": ""}
        command = shlex.split(options.command) if options.command else [sys.executable, "-m", "forma_mcp"]
        client = StdioClient(command, env=env, cwd=None if options.command else str(ROOT))
        print(f"initialize {client.initialize_s:.2f}s, {len(client.tools())} tools")
        calls = (full_calls if options.profile == "full" else core_calls)(data)
        failures = run(calls, client)
        client.close()
        failures += [f"not JSON-RPC on stdout: {line!r}" for line in client.stray]
    print("\n".join(["", *failures, f"{len(failures)} failures" if failures else "every tool answered"]))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
