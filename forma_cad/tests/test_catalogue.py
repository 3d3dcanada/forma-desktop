"""The catalogue is written without the kernel; this holds it to what the kernel builds."""
from __future__ import annotations

import inspect
import json
import math
import os
import subprocess
import sys
import unittest

from build123d import Align, Compound, Cylinder, Plane, Pos, Rot, Shape

from forma_cad import catalogue, geometry, ops, paths
from forma_cad.contract import measure_shape
from forma_cad.scene import Feature, _make_primitive_shape


class Catalogue(unittest.TestCase):
    def test_defaults_are_the_kernels_own(self):
        """A shape built with nothing given measures the same as one given every listed default."""
        for kind, schema in catalogue.PRIMITIVE_PARAMS.items():
            if kind in ("group", "import", "sketch") or any(spec.required for spec in schema):
                continue
            with self.subTest(kind):
                defaults = {spec.name: spec.default for spec in schema if spec.default is not None}
                bare = measure_shape(_make_primitive_shape(Feature(id="a", type=kind)))
                told = measure_shape(_make_primitive_shape(Feature(id="a", type=kind, params=defaults)))
                self.assertGreater(bare["volume"], 0)
                self.assertEqual(bare, told)

    def test_every_listed_parameter_is_read(self):
        """The template functions take exactly the parameters the catalogue lists."""
        from forma_cad import templates
        for kind in ("grommet", "flap", "mounting_hole", "connector", "torpedo", "teardrop", "ogive", "airfoil",
                     "light_bezel"):
            make = getattr(templates, kind, None) or getattr(templates, f"make_{kind}", None)
            if make is None or list(inspect.signature(make).parameters) in (["params"], ["p"]):
                continue
            with self.subTest(kind):
                self.assertEqual({spec.name for spec in catalogue.PRIMITIVE_PARAMS[kind]},
                                 set(inspect.signature(make).parameters))

    def test_every_example_call_builds(self):
        from forma_cad.capabilities import CAPABILITIES
        built = 0
        for entry in CAPABILITIES.capabilities:
            call = entry.example_call
            if isinstance(call, dict):
                call = call.get("args", {}).get("feature") or call
            kind = call.get("type") if isinstance(call, dict) else None
            if kind not in catalogue.PRIMITIVES or kind in ("group", "import", "mesh", "script"):
                continue
            with self.subTest(kind):
                params = call.get("params")
                given = catalogue.feature_input(kind, params=json.loads(params) if isinstance(params, str) else params)
                self.assertGreater(measure_shape(_make_primitive_shape(
                    Feature(id="a", type=kind, params=given["params"])))["volume"], 0)
                built += 1
        self.assertGreater(built, 15)

    def test_no_kernel_needed(self):
        code = ("import sys, forma_cad.capabilities, forma_cad.catalogue, forma_cad.routes;"
                "print([m for m in sys.modules if m.split('.')[0] in ('OCP', 'build123d', 'numpy')])")
        self.assertEqual("[]", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                              check=True).stdout.strip())


if __name__ == "__main__":
    unittest.main()
