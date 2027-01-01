"""GaryCAD MCP — geometry lint tools (WO-126).

`gary_lint` answers "is there anything in this part that will make the kernel produce
garbage" — a coincident face, a body under the floor, a wall thinner than the nozzle can lay.
`gary_min_wall` answers "how thick is the material around this point", which is the question
a socket, a boss and a bore all raise and which nothing in GaryCAD could answer before.

Neither ever blocks a build. They return findings; the caller decides.
"""

import json
import os
import time

from ..warm import WarmError, call


def register_lint_tools(server, forma_root):

    @server.tool()
    def gary_lint(path: str, eps: float = 0.05, min_wall_mm: float = 0.8,
                   floor: float = 0.0, samples: int = 2000) -> str:
        """Check a STEP or STL for the geometry that breaks booleans and prints.

        Findings: `coincident` (two planar faces of different bodies on the same plane and
        overlapping — a boolean there makes a zero-thickness sliver; overlap them by 0.5 mm or
        hold them 0.5 mm apart), `below_floor` (a body reaching under the deck plane), and
        `thin_wall` (measured by ray cast, with the bbox of where the minimum was found).

        Run it BEFORE a boolean, not after the STL is broken.

        Args:
            path: Absolute path to a .step/.stp or a mesh (.stl/.3mf/.obj/.ply)
            eps: Coincidence tolerance in mm (default 0.05). A pair further apart is fine.
            min_wall_mm: Wall limit in mm (default 0.8, one nozzle width). 0 skips the check.
            floor: The deck plane; a body below it is a finding. Pass a large negative to skip.
            samples: Ray samples for the wall check (default 2000).
        """
        if not os.path.exists(path):
            return json.dumps({"ok": False, "errors": [f"file not found: {path}"]})
        started = time.time()
        try:
            result = call("forma_cad.lint:lint_file", path, eps=eps, min_wall_mm=min_wall_mm,
                          floor=floor, samples=samples)
        except WarmError as e:
            return json.dumps({"ok": False, "errors": [f"lint failed: {e}"], "paths": {"input": path}})
        result["elapsed_s"] = round(time.time() - started, 2)
        return json.dumps({"ok": True, "result": result, "paths": {"input": path}})

    @server.tool()
    def gary_min_wall(path: str, around: str = "", dia: float = 20.0,
                       samples: int = 2000) -> str:
        """Measure wall thickness at a place, in mm, by ray cast.

        Returns min / p05 / median / max, how many samples were valid, and `hit_bbox`: where
        the thinnest readings are. Use it on the rock around a socket, the wall beside a bore,
        the web under a boss — anywhere "is there enough material there" decides the design.

        Args:
            path: Absolute path to a .step/.stp or a mesh
            around: "x,y,z" in mm — the centre of the region to measure. Blank = the whole part.
            dia: Diameter in mm of the sphere sampled around that point (default 20).
            samples: Ray samples (default 2000).
        """
        if not os.path.exists(path):
            return json.dumps({"ok": False, "errors": [f"file not found: {path}"]})
        point = None
        if around:
            try:
                point = [float(v) for v in around.replace(" ", "").split(",")]
                if len(point) != 3:
                    raise ValueError
            except ValueError:
                return json.dumps({"ok": False, "errors": ['around must be "x,y,z" in mm']})
        started = time.time()
        try:
            facts = call("forma_mcp.kernel:min_wall", path, around=point, dia=dia, samples=samples)
        except WarmError as e:
            return json.dumps({"ok": False, "errors": [f"min_wall failed: {e}"]})
        facts["around"] = point
        facts["dia"] = dia
        facts["elapsed_s"] = round(time.time() - started, 2)
        return json.dumps({"ok": True, "result": facts, "paths": {"input": path}})
