"""`import build123d` without the two libraries it brings in for rare jobs: a third of its time and 60 MB.

It takes one name from scikit-learn, for turning an STL into faces, and two from IPython, for how a list of shapes
prints. They get a stand-in here that brings the real one in when it is first called. Nobody else sees the stand-ins:
they are out of the way again as soon as build123d is loaded."""
from __future__ import annotations

import importlib
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import PathFinder
import sys
from types import ModuleType

LATER = {"sklearn.cluster": ("DBSCAN",), "IPython.lib.pretty": ("RepresentationPrinter", "pretty")}


def _when_called(module: str, name: str):
    def real(*args, **options):
        return getattr(importlib.import_module(module), name)(*args, **options)
    real.__name__ = name
    return real


def _stand_ins() -> dict[str, ModuleType]:
    made: dict[str, ModuleType] = {}
    for module, names in LATER.items():
        top = module.partition(".")[0]
        if top in sys.modules:
            continue                        # the real one is here already
        parts = module.split(".")
        for end in range(1, len(parts) + 1):
            package = made.setdefault(".".join(parts[:end]), ModuleType(".".join(parts[:end])))
            package.__path__ = []
        for name in names:
            setattr(made[module], name, _when_called(module, name))
    return made


class _Lightly(Loader):
    def __init__(self, loader):
        self.loader = loader

    def __getattr__(self, name):
        return getattr(self.loader, name)

    def create_module(self, spec):
        return self.loader.create_module(spec)

    def exec_module(self, module):
        put = _stand_ins()
        sys.modules.update(put)
        try:
            self.loader.exec_module(module)
        finally:
            for name, stand_in in put.items():
                if sys.modules.get(name) is stand_in:
                    del sys.modules[name]


class Build123dLightly(MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name != "build123d":
            return None
        spec = PathFinder.find_spec(name, path)
        if spec is not None and spec.loader is not None:
            spec.loader = _Lightly(spec.loader)
        return spec
