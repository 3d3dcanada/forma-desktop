"""Measured process reviews, with no printer or external provider required."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import trimesh

from forma_cad import dfm


class DfmReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="garycad-dfm-test-")
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "part.stl"

    def write_mesh(self, mesh):
        mesh.export(self.path)
        return str(self.path)

    def box(self, size=(20, 10, 2), z=0):
        mesh = trimesh.creation.box(extents=size)
        mesh.apply_translation([0, 0, z + size[2] / 2])
        return self.write_mesh(mesh)

    def test_default_fdm_combines_real_measures(self):
        result = dfm.review(self.box())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["process"], "fdm")
        self.assertAlmostEqual(result["measured"]["volume"], 400, places=3)
        self.assertEqual(result["measured"]["size"], [20, 10, 2])
        checks = result["checks"]
        self.assertEqual(checks["overhangs"]["worstOverhangDeg"], 0)
        self.assertAlmostEqual(checks["min_wall"]["p05_mm"], 2, places=3)
        self.assertAlmostEqual(checks["first_layer_contact"]["area_mm2"], 200, places=3)
        self.assertEqual(checks["bridges"]["max_span_mm"], 0)
        json.dumps(result, allow_nan=False)

    def test_step_bbox_ignores_tessellation_padding(self):
        import math
        from build123d import Cylinder
        shape = Cylinder(3, 2).wrapped
        with mock.patch("forma_cad.geometry.load_shape", return_value=shape):
            _, _, _, measured = dfm._load("virtual.step")
        self.assertEqual(measured["size"], [6, 6, 2])
        self.assertAlmostEqual(measured["volume"], 18 * math.pi, places=5)

    def test_floating_part_has_no_first_layer_contact(self):
        result = dfm.review(self.box(z=5))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["checks"]["first_layer_contact"]["area_mm2"], 0)
        self.assertEqual(result["checks"]["first_layer_contact"]["status"], "review")
        self.assertEqual(result["checks"]["overhangs"]["worstOverhangDeg"], 90)

    def test_thin_wall_reports_measured_violation(self):
        result = dfm.review(self.box(size=(20, 10, .7)))
        wall = result["checks"]["min_wall"]
        self.assertAlmostEqual(wall["p05_mm"], .7, places=3)
        self.assertEqual(wall["status"], "review")

    def test_bridge_span_uses_supported_ends_not_beam_width(self):
        parts = []
        for center, size in [([2, 4, 5], [4, 8, 10]), ([22, 4, 5], [4, 8, 10]),
                             ([12, 4, 11], [24, 8, 2])]:
            mesh = trimesh.creation.box(extents=size)
            mesh.apply_translation(center)
            parts.append(mesh)
        bridge = trimesh.boolean.union(parts, engine="manifold")
        result = dfm.review(self.write_mesh(bridge))
        self.assertTrue(result["ok"], result)
        facts = result["checks"]["bridges"]
        self.assertAlmostEqual(facts["max_span_mm"], 16, places=3, msg=facts)
        self.assertAlmostEqual(result["checks"]["first_layer_contact"]["area_mm2"], 64)
        self.assertAlmostEqual(result["measured"]["volume"], 1024)

    def test_cantilever_is_not_a_supported_bridge(self):
        post = trimesh.creation.box(extents=[4, 8, 10])
        post.apply_translation([2, 4, 5])
        beam = trimesh.creation.box(extents=[24, 8, 2])
        beam.apply_translation([12, 4, 11])
        result = dfm.review(self.write_mesh(trimesh.boolean.union([post, beam], engine="manifold")))
        facts = result["checks"]["bridges"]
        self.assertEqual(facts["max_span_mm"], 0)
        self.assertGreater(facts["unverified_underside_area_mm2"], 0)

    def test_sheet_and_cnc_never_claim_automatic_manufacturing_approval(self):
        path = self.box()
        for process in ("sheet_metal", "cnc"):
            with self.subTest(process=process):
                result = dfm.review(path, process)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["review_status"], "review_required")
                self.assertGreater(len(result["coverage"]["unverified"]), 2)
                self.assertAlmostEqual(result["checks"]["min_wall"]["p05_mm"], 2, places=3)
                self.assertIn("no automatic geometry analyzer", result["coverage"]["notes"])

    def test_invalid_input_is_a_contract_error(self):
        for path, process in [("/missing.stl", "fdm"), (self.box(), "magic")]:
            result = dfm.review(path, process)
            self.assertFalse(result["ok"])
            self.assertIsNone(result["measured"])
            self.assertTrue(result["error"])

    def test_empty_mesh_refused_without_traceback(self):
        self.path.write_text("solid empty\nendsolid empty\n")
        result = dfm.review(str(self.path))
        self.assertFalse(result["ok"])
        self.assertIn("error", result)

    def test_partial_mold_facts_remain_partial(self):
        path = self.box()
        partial = {"partial": True, "partial_sections": ["undercuts"],
                   "draft": {"wall_area_mm2": 120}, "undercuts": {"error": "no ray backend"},
                   "projection": {"projected_area_mm2": 200}}
        with mock.patch.object(dfm, "_mold_facts", return_value=partial):
            result = dfm.review(path, "injection_molding")
        self.assertFalse(result["ok"])
        self.assertTrue(result["partial"])
        self.assertIn("undercuts", result["error"])
        self.assertEqual(result["checks"]["draft"]["wall_area_mm2"], 120)
        self.assertEqual(result["measured"]["volume"], 400)

    def test_mold_subprocess_preserves_exit_two_and_disables_telemetry(self):
        completed = mock.Mock(returncode=2, stdout='{"partial":true,"partial_sections":["draft"]}', stderr="")
        with mock.patch.object(dfm.subprocess, "run", return_value=completed) as run:
            facts = dfm._mold_facts(trimesh.creation.box())
        self.assertTrue(facts["partial"])
        self.assertEqual(run.call_args.kwargs["env"]["CADGEN_TELEMETRY"], "0")
        self.assertEqual(run.call_args.kwargs["env"]["DO_NOT_TRACK"], "1")

    def test_service_refuses_path_outside_project_and_library_roots(self):
        from forma_cad.service import Handler
        handler = Handler.__new__(Handler)
        result = handler._dfm({"path": self.box()})
        self.assertFalse(result["ok"])
        self.assertIn("projects", result["error"])

    def test_service_and_mcp_use_the_same_review(self):
        import asyncio
        from forma_cad import service
        from forma_mcp.server import server

        path = self.box()
        handler = service.Handler.__new__(service.Handler)
        with mock.patch.object(service, "PROJECTS_ROOT", self.tmp.name):
            response = handler._dfm({"path": path})
        self.assertTrue(response["ok"], response)
        called = asyncio.run(server.call_tool("gary_dfm", {"path": path}))
        content = called[0][0].text if isinstance(called, tuple) else called[0].text
        mcp = json.loads(content)
        self.assertEqual(mcp["measured"], response["measured"])
        self.assertEqual(mcp["checks"], response["checks"])

    def test_http_route_dispatches_review_with_client_header(self):
        from http.server import ThreadingHTTPServer
        import threading
        import urllib.request
        from forma_cad import service

        path = self.box()
        http = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(service, "PROJECTS_ROOT", self.tmp.name):
                request = urllib.request.Request(
                    f"http://127.0.0.1:{http.server_port}/forma/dfm",
                    data=json.dumps({"path": path}).encode(),
                    headers={"Content-Type": "application/json", service.CLIENT_HEADER: service.CLIENT_TOKEN},
                )
                with urllib.request.urlopen(request, timeout=10) as response:
                    result = json.load(response)
                    self.assertEqual(response.status, 200)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["measured"]["volume"], 400)
                self.assertEqual(result["process"], "fdm")
        finally:
            http.shutdown()
            http.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
