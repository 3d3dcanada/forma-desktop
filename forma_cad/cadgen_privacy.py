"""GaryCAD's no-telemetry policy at every Python process boundary (WO-A1).

The vendored text-to-cad package is two things: the library `cad`, which builds in the process
that imports it, and `cad_server`, a daemon that keeps documents, checks for updates and counts
usage. GaryCAD uses the library alone. Its processes cannot import the server at all, so there is
nothing here that could send, and a script's `@model` runs as the plain function it is instead of
asking a daemon to build it. It also takes out the library's hook on `import build123d`.
"""
from __future__ import annotations

from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import PathFinder
import os
import sys

from .light import Build123dLightly


POLICY = {
    "CAD_TELEMETRY": "0",
    "CADGEN_TELEMETRY": "0",
    "DO_NOT_TRACK": "1",
    "CAD_UPDATE_CHECK": "0",
    "GARY_TELEMETRY_HARD_DISABLE": "1",
}
_REFUSED = {"cad_server", "cad_mcp"}
_MODELS = "cad.engine.model"


def privacy_env(extra: dict | None = None) -> dict:
    """Return a child environment whose callers cannot re-enable tracking."""
    return {**os.environ, **(extra or {}), **POLICY}


class _LibraryOnly(MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in _REFUSED:
            raise ModuleNotFoundError(f"GaryCAD does not run {name}: it uses the cad library alone", name=name)
        if name != _MODELS:
            return None
        spec = PathFinder.find_spec(name, path)
        if spec is not None:
            spec.loader = _PlainModels(spec.loader)
        return spec


class _PlainModels(Loader):
    """`cad.engine.model` as it is, but for what calling a model does."""

    def __init__(self, loader):
        self.loader = loader

    def __getattr__(self, name):
        return getattr(self.loader, name)

    def create_module(self, spec):
        return self.loader.create_module(spec)

    def exec_module(self, module):
        self.loader.exec_module(module)
        module.Model.__call__ = _call


def _call(model):
    """The part a model's function returns, in the handle a child model's call gives (`.shape`)."""
    from cad.engine.api import Document

    made = model.function()
    if hasattr(made, "label") and not made.label:
        made.label = model.name
    return Document.inside(model, made)


def _import_the_kernel_plainly() -> None:
    """Take out the library's hook that makes `import build123d` lazy. With it, a script that imports
    bd_warehouse first loads build123d's modules in another order, and `with Locations(...)` then does
    nothing, without an error."""
    from cad._internal import lazy_kernel

    lazy_kernel.install = lambda: None
    sys.meta_path[:] = [finder for finder in sys.meta_path if not isinstance(finder, lazy_kernel.LazyKernelFinder)]
    for name in lazy_kernel.KERNEL:
        if name in sys.modules and not lazy_kernel.loaded(name):
            sys.modules[name].__file__      # any attribute loads it


def enforce_privacy() -> None:
    """Apply the policy to this process and to every process it starts."""
    os.environ.update(POLICY)
    if not any(isinstance(finder, _LibraryOnly) for finder in sys.meta_path):
        sys.meta_path.insert(0, _LibraryOnly())
        _import_the_kernel_plainly()
        sys.meta_path.insert(0, Build123dLightly())
