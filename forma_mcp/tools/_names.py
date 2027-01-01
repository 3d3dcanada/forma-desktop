"""Project-name guard for MCP tools that take a project name from a model.

The HTTP service validates names with `forma_cad.service.safe_project`; the MCP tools used to
build `projects/<name>` paths straight from the argument, so a model that answered
`project="../../tmp/x"` would have written outside the tree. Same rule as the service, without
importing the whole HTTP module (and OCP) into the MCP process for one regex.
"""

from __future__ import annotations

import os
import re
import sys

_PROJECT_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}")


def data_root(forma_root: str) -> str:
    """The writable folder that holds projects/. The installed program folder may be read-only,
    so this comes from forma_cad.paths; an explicit other root is an isolated test."""
    from forma_cad.paths import DATA_ROOT, GARY_ROOT
    return DATA_ROOT if os.path.realpath(forma_root) == os.path.realpath(GARY_ROOT) else forma_root


def python_bin() -> str:
    """The interpreter for child processes."""
    return os.environ.get("GARY_PYTHON") or sys.executable


def safe_project(forma_root: str, name: str) -> str:
    """Return the name unchanged, or raise ValueError with a message a model can act on."""
    name = (name or "").strip()
    if not _PROJECT_RE.fullmatch(name):
        raise ValueError(
            f"invalid project name {name!r}: letters, digits, '_' and '-' only, up to 64 characters, "
            "no slashes or dots"
        )
    root = os.path.realpath(os.path.join(data_root(forma_root), "projects"))
    target = os.path.realpath(os.path.join(root, name))
    if target != os.path.join(root, name) and not target.startswith(root + os.sep):
        raise ValueError(f"project escapes projects root: {name!r}")
    return name


def source_name(filename: str) -> str:
    """"plate" and "plate.py" both name plate.py."""
    name = filename if filename.endswith(".py") else f"{filename}.py"
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.py", name):
        raise ValueError("filename must be a plain name such as bracket or bracket.py, without folders")
    return name


def generation_paths(project_dir: str, filename: str, output: str = "") -> tuple[str, str]:
    """Resolve generated files within the selected project, including symlink targets."""
    filename = source_name(filename)
    root = os.path.realpath(project_dir)
    source = os.path.realpath(os.path.join(root, filename))
    step = os.path.realpath(output or os.path.join(root, "STEP", os.path.splitext(filename)[0] + ".step"))
    for path in (source, step):
        if not path.startswith(root + os.sep):
            raise ValueError("generated paths must stay inside the selected project")
    if not source.endswith(".py") or not step.endswith((".step", ".stp")):
        raise ValueError("generated paths must end in .py and .step/.stp")
    return source, step
