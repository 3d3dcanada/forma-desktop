"""Where GaryCAD is, and where projects go. No imports beyond the standard library: this runs first."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def installed() -> bool:
    """True when this runs from a Python's site-packages, false from a clone or the desktop app."""
    return os.path.basename(ROOT) in ("site-packages", "dist-packages")


def user_data(system: str = sys.platform, home: str | None = None, env=os.environ) -> str:
    """The desktop app's own data folder, so that a part an agent makes is there in the app too."""
    home = home or os.path.expanduser("~")
    if system == "win32":
        base = env.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    elif system == "darwin":
        base = os.path.join(home, "Library", "Application Support")
    else:
        base = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return os.path.join(base, "ca.3d3d.forma")


def settle() -> None:
    """An installed package must not write beside its own code. A folder that is set already wins."""
    if installed() and not os.environ.get("GARY_DATA_DIR"):
        os.environ["GARY_DATA_DIR"] = user_data()


def version() -> str:
    from importlib.metadata import PackageNotFoundError, version as of
    if installed():
        try:
            return of("garycad")
        except PackageNotFoundError:
            pass
    try:
        import tomllib
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as stream:
            return tomllib.load(stream)["project"]["version"]
    except (OSError, KeyError):
        return "unknown"


def install_line(extra: str) -> str:
    """The exact words that add an extra to the GaryCAD that is running."""
    from .launch import source
    where = source()
    if not installed():
        return f'"{sys.executable}" -m pip install -e "{ROOT}[{extra}]"'
    if where["kind"] == "uvx":
        return f'uvx {where["finds"]}--from "{where["package"]}[{extra}]" garycad setup'
    if where["kind"] == "tool":
        return f'uv tool install {where["finds"]}--force "{where["package"]}[{extra}]"'
    return f'"{sys.executable}" -m pip install {where["finds"]}"{where["package"]}[{extra}]"'
