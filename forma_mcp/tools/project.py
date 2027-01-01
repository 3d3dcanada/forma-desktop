"""GaryCAD MCP — Project management tools."""

import json
import os

SPEC_TEMPLATE = """# {name}

## Overview

[Part/assembly description]

## Parameters

- Material: ASA
- [Key dimensions]

## Print Profile

- Material: ASA
- Nozzle: 260C
- Bed: 110C
- Walls: 4
- Infill: 80% gyroid

## Drawing Numbers

- DWG-3D3D-{prefix}-001: [Part name]
"""


def register_project_tools(server, forma_root):
    from ._names import data_root
    projects_dir = os.path.join(data_root(forma_root), "projects")

    @server.tool()
    def gary_project_list() -> str:
        """List all GaryCAD projects and their contents."""
        if not os.path.isdir(projects_dir):
            return json.dumps({"ok": True, "result": {"projects": []}})

        projects = []
        for name in sorted(os.listdir(projects_dir)):
            pdir = os.path.join(projects_dir, name)
            if not os.path.isdir(pdir):
                continue

            proj = {"name": name, "files": {}}
            for root, dirs, files in os.walk(pdir):
                rel = os.path.relpath(root, pdir)
                for f in sorted(files):
                    fpath = os.path.join(rel, f) if rel != "." else f
                    ext = os.path.splitext(f)[1].lower()
                    category = {
                        ".py": "sources",
                        ".step": "step",
                        ".stp": "step",
                        ".dxf": "drawings",
                        ".pdf": "drawings",
                        ".gcode": "gcode",
                        ".stl": "mesh",
                        ".3mf": "mesh",
                        ".md": "docs",
                    }.get(ext, "other")
                    proj["files"].setdefault(category, []).append(fpath)
            projects.append(proj)

        return json.dumps({"ok": True, "result": {"projects": projects}})

    @server.tool()
    def gary_project_create(
        name: str,
        description: str = "",
        material: str = "ASA",
    ) -> str:
        """Create a new GaryCAD project with SPEC.md template and directory structure.

        Args:
            name: Project name (kebab-case, e.g., 'cable-junction')
            description: Short description for the SPEC.md
            material: Default material (default: ASA)
        """
        from ._names import safe_project
        try:
            name = safe_project(forma_root, name)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)})
        pdir = os.path.join(projects_dir, name)
        if os.path.exists(pdir):
            return json.dumps({
                "ok": False,
                "errors": [f"Project '{name}' already exists at {pdir}"],
            })

        os.makedirs(pdir, exist_ok=True)
        for subdir in ["STEP", "DXF", "gcode"]:
            os.makedirs(os.path.join(pdir, subdir), exist_ok=True)

        prefix = name.upper().replace("-", "")[:6]
        spec = SPEC_TEMPLATE.format(
            name=name.replace("-", " ").title(),
            prefix=prefix,
        )
        if description:
            spec = spec.replace("[Part/assembly description]", description)

        spec_path = os.path.join(pdir, "SPEC.md")
        with open(spec_path, "w") as f:
            f.write(spec)

        return json.dumps({
            "ok": True,
            "result": {"created": name},
            "paths": {
                "project": pdir,
                "spec": spec_path,
            },
        })
