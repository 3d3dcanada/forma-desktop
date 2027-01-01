#!/usr/bin/env python3
"""Builds what a person installs: the garycad wheel, the parts wheel, and garycad.mcpb for Claude Desktop.

    python scripts/build_mcp.py [folder]        needs uv; the default folder is dist/

The .mcpb is the `uv` kind (https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md): it holds
the wheel and a pyproject.toml, and Claude Desktop fetches the rest on first start.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SERVER = "from forma_mcp.__main__ import main\n\nmain()\n"


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist").resolve()
    out.mkdir(parents=True, exist_ok=True)
    for folder in (ROOT, ROOT / "domains"):
        subprocess.run(["uv", "build", "--quiet", "--wheel", "-o", str(out), str(folder)], check=True)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    wheel = out / f"garycad-{project['version']}-py3-none-any.whl"
    bundle(out / "garycad.mcpb", wheel, project)
    for path in (*sorted(out.glob("*.whl")), out / "garycad.mcpb"):
        print(f"{path.stat().st_size / 1e6:6.1f} MB  {path}")


def bundle(path: Path, wheel: Path, project: dict) -> None:
    manifest = {
        "manifest_version": "0.4", "name": "garycad", "display_name": "GaryCAD", "version": project["version"],
        "description": project["description"], "author": {"name": "3D3D"}, "license": "AGPL-3.0-only", "keywords": project["keywords"],
        "server": {"type": "uv", "entry_point": "src/server.py",
                   "mcp_config": {"command": "uv", "args": ["run", "--directory", "${__dirname}", "src/server.py"]}},
        "compatibility": {"platforms": ["darwin", "linux", "win32"], "runtimes": {"python": project["requires-python"]}},
    }
    needs = (f'[project]\nname = "garycad-for-claude-desktop"\nversion = "{project["version"]}"\n'
             f'requires-python = "{project["requires-python"]}"\ndependencies = ["garycad"]\n\n'
             f'[tool.uv.sources]\ngarycad = {{ path = "{wheel.name}" }}\n')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        archive.writestr("pyproject.toml", needs)
        archive.writestr("src/server.py", SERVER)
        archive.write(wheel, wheel.name)


if __name__ == "__main__":
    main()
