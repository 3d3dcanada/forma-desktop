"""Build step for garycad: what goes out of `domains/`, by the allow list of packaging/public_domains.py."""
from pathlib import Path
import runpy

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        script = root / "packaging" / "public_domains.py"
        public = runpy.run_path(str(script))["build"]() if script.exists() else root / "domains"      # a source package holds the public ones already
        for path in public.rglob("*"):
            # The index of the parts goes along; the files are the package garycad-parts, 30 times the size of GaryCAD.
            if path.is_file() and (path.name == "manifest.json" or "parts" not in path.relative_to(public).parts):
                build_data["force_include"][str(path)] = f"domains/{path.relative_to(public).as_posix()}"
