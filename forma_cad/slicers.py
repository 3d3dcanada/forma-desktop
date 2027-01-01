"""The slicers GaryCAD knows, and where each one sits on a computer. The one list: the trial slice, the printer
tools and "Send to slicer" all look here. Opening a part in a slicer starts no slicing and no print."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import threading

from .errors import InputError, NotFound, OpError

# name: (programs on the PATH, files, Flatpak). The first PrusaSlicer passes GaryCAD's own printer presets.
KNOWN = {
    "PrusaSlicer": (("prusa-slicer", "PrusaSlicer", "prusaslicer"),
                    ("~/Applications/prusaslicer-3d3d", "/Applications/PrusaSlicer.app",
                     "/Applications/Original Prusa Drivers/PrusaSlicer.app",
                     "C:/Program Files/Prusa3D/PrusaSlicer/prusa-slicer.exe"), "com.prusa3d.PrusaSlicer"),
    "OrcaSlicer": (("orca-slicer", "OrcaSlicer"),
                   ("/Applications/OrcaSlicer.app", "C:/Program Files/OrcaSlicer/orca-slicer.exe"), "com.orcaslicer.OrcaSlicer"),
    "Bambu Studio": (("bambu-studio", "BambuStudio"),
                     ("/Applications/BambuStudio.app", "C:/Program Files/Bambu Studio/bambu-studio.exe"),
                     "com.bambulab.BambuStudio"),
    "ElegooSlicer": (("elegoo-slicer", "ElegooSlicer"), ("/Applications/ElegooSlicer.app",), None),
    "SuperSlicer": (("superslicer", "SuperSlicer", "super-slicer"), ("/Applications/SuperSlicer.app",), None),
    "Cura": (("cura", "UltiMaker-Cura"), ("/Applications/UltiMaker Cura.app",), None),
}
APPIMAGES = ("~/Applications", "~/Applications/*", "~", "~/.local/bin")     # as in PrusaSlicer-2.9.6-x64.AppImage
FLATPAKS = ("~/.local/share/flatpak", "/var/lib/flatpak")
OPENS_S = 1.0           # a slicer that cannot start is gone by then


def installed() -> list[dict]:
    """The slicers on this computer, GARY_SLICER first: {name, argv, flatpak?}."""
    found = {}
    chosen = os.environ.get("GARY_SLICER", "").strip()
    if chosen and (path := shutil.which(os.path.expanduser(chosen))):
        found[_name_of(path)] = {"argv": [path]}
    for name, (programs, files, flatpak) in KNOWN.items():
        if name not in found and (argv := _file(files) or _program(programs) or _appimage(name)):
            found[name] = {"argv": argv}
        elif name not in found and flatpak and (branch := _flatpak(flatpak)):
            found[name] = {"argv": ["flatpak", "run", f"--branch={branch}", flatpak], "flatpak": True}
    return [{"name": name, **one} for name, one in found.items()]


def _name_of(path: str) -> str:
    plain = _plain(os.path.basename(path))
    return next((name for name in KNOWN if _plain(name) in plain), os.path.splitext(os.path.basename(path))[0])


def _plain(text: str) -> str:
    return "".join(letter for letter in text.lower() if letter.isalnum())


def _file(places) -> list[str] | None:
    for path in map(os.path.expanduser, places):
        if path.endswith(".app"):
            inside = sorted(glob.glob(os.path.join(glob.escape(path), "Contents", "MacOS", "*")), key=len)
            if inside:
                return [inside[0]]
        elif _runs(path):
            return [path]
    return None


def _program(names) -> list[str] | None:
    return next(([path] for path in map(shutil.which, names) if path), None)


def _appimage(name: str) -> list[str] | None:
    """The newest AppImage of that slicer in the places where people keep them."""
    found = [path for folder in APPIMAGES for path in glob.glob(os.path.join(os.path.expanduser(folder), "*.[aA]pp[iI]mage"))
             if _plain(name) in _plain(os.path.basename(path)) and _runs(path)]
    return [max(found, key=os.path.getmtime)] if found else None


def _runs(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _flatpak(app: str) -> str | None:
    """The branch of a Flatpak, the stable one if it is there. Read from the disk: asking flatpak takes a second."""
    if not shutil.which("flatpak"):
        return None
    found = {os.path.basename(path) for root in FLATPAKS
             for path in glob.glob(os.path.join(os.path.expanduser(root), "app", app, "*", "*"))
             if os.path.exists(os.path.join(path, "active"))}
    return "stable" if "stable" in found else min(found, default=None)


def command(slicer: dict, folder: str) -> list[str]:
    """The words that start it, with leave to read `folder`: a Flatpak sees no file it was not shown."""
    argv = slicer["argv"]
    return [*argv[:2], f"--filesystem={folder}", *argv[2:]] if slicer.get("flatpak") else list(argv)


def prusa() -> dict | None:
    """The one that slices without a window, for the trial slice and the printer tools."""
    return next((one for one in installed() if one["name"] == "PrusaSlicer"), None)


def pick(name: str | None = None) -> dict:
    """The slicer with that name, or the first one."""
    found = installed()
    if not found:
        raise NotFound("no slicer is installed on this computer",
                       hint=f"Install one of {', '.join(KNOWN)}, or export a 3MF and open it where your slicer is.")
    if name is None:
        return found[0]
    for one in found:
        if one["name"] == name:
            return one
    raise InputError(f"{name!r} is not installed", hint=f"Installed here: {', '.join(one['name'] for one in found)}.")


def open_file(slicer: dict, path: str) -> None:
    """Open a file in the slicer's own window. It is a program apart: it stays when GaryCAD closes."""
    # What GaryCAD's own Python was told about itself would confuse a slicer that brings a Python along.
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTHON", "GARY_", "FORMA_"))}
    apart = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
             if sys.platform == "win32" else {"start_new_session": True})
    try:
        program = subprocess.Popen([*command(slicer, os.path.dirname(path)), path], cwd=os.path.expanduser("~"), env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **apart)
    except OSError as exc:
        raise OpError(f"{slicer['name']} did not start: {exc.strerror or exc}") from exc
    try:
        ended = program.wait(OPENS_S)
    except subprocess.TimeoutExpired:
        threading.Thread(target=program.wait, name="slicer", daemon=True).start()    # so that it leaves no zombie
        return
    if ended:       # 0: it handed the file to a window that was open already
        raise OpError(f"{slicer['name']} closed again at once (code {ended})",
                      hint=f"Start {slicer['name']} yourself and open {os.path.basename(path)} from the project's exports folder.")
