#!/usr/bin/env python3
"""Headless, repeatable benchmark for GaryCAD's parametric CAD hot path.

The orchestrator starts isolated worker processes so import/startup cost and peak
RSS are observable. All generated projects stay under the selected run directory.
No browser or UI process is involved.
"""
from __future__ import annotations

import argparse
import cProfile
import copy
import json
import os
import pstats
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any, Callable


REPO_ROOT = Path(__file__).resolve().parents[1]
PYTHON = REPO_ROOT / ".venv" / "bin" / "python"
HOST = "127.0.0.1"
PORT = 4193


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * fraction
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    weight = index - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def summary(values: list[float]) -> dict[str, float | int]:
    return {
        "samples": len(values),
        "median_s": median(values) if values else 0.0,
        "min_s": min(values) if values else 0.0,
        "max_s": max(values) if values else 0.0,
        "p10_s": percentile(values, 0.10),
        "p90_s": percentile(values, 0.90),
    }


def read_rss_bytes(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        pass
    return 0


class RssMonitor:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.peak = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(0.01):
            self.peak = max(self.peak, read_rss_bytes(self.pid))

    def __enter__(self) -> "RssMonitor":
        self.peak = read_rss_bytes(self.pid)
        self._thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)
        self.peak = max(self.peak, read_rss_bytes(self.pid))


def profiled(call: Callable[[], Any]) -> tuple[Any, float, float]:
    profiler = cProfile.Profile()
    started = time.perf_counter()
    result = profiler.runcall(call)
    wall = time.perf_counter() - started
    stats = pstats.Stats(profiler)
    occt_native = sum(
        row[2]
        for key, row in stats.stats.items()
        if "OCP.OCP." in key[2]
    )
    return result, wall, occt_native


def timed(call: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    result = call()
    return result, time.perf_counter() - started


def append_profile(
    samples: dict[str, list[dict[str, float]]],
    name: str,
    call: Callable[[], Any],
) -> Any:
    result, wall, native = profiled(call)
    samples[name].append({"wall_s": wall, "occt_native_s": native})
    return result


def direct_worker(run_dir: Path, trials: int) -> dict[str, Any]:
    os.environ["GARY_DATA_DIR"] = str(run_dir / "data")
    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(REPO_ROOT / "packages" / "cadpy" / "src"))

    from forma_cad import geometry, regen, scene, service, tessellate
    import cadpy.generation as cadpy_generation
    import cadpy.step_artifacts as cadpy_step_artifacts

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "data").mkdir(parents=True, exist_ok=True)

    # Warm Python imports and lazy build123d constants. Warm samples model the
    # resident service. Process startup is measured separately by the HTTP run.
    warm = scene._evaluate_impl(
        [scene.Feature(id="box_000", type="box", params={"size": [45, 20, 20]})],
        {},
    )
    tessellate.tessellate_with_faces(warm)

    # Deterministic replay-work probe. This counts actual evaluator calls rather
    # than inferring cache behavior from source.
    cache_probe_features = [
        scene.Feature(
            id=f"box_{index + 1:03d}",
            type="box",
            params={"size": [10.0, 10.0, 10.0]},
            transform={"pos": [index * 20.0, 0.0, 0.0]},
        )
        for index in range(3)
    ]
    cache_probe_store: dict[str, Any] = {}
    scene._evaluate_impl(cache_probe_features, cache_probe_store)
    replay_counts: dict[str, dict[str, int]] = {}
    original_make = scene._make_primitive_shape
    original_boolean = scene.ops.boolean
    for label, edited_index in (("unchanged", None), ("edit_last", 2), ("edit_first", 0)):
        probe = copy.deepcopy(cache_probe_features)
        if edited_index is not None:
            probe[edited_index].params = {"size": [10.5, 10.0, 10.0]}
        counts = {"primitive_calls": 0, "boolean_calls": 0}

        def counted_make(feature: Any) -> Any:
            counts["primitive_calls"] += 1
            return original_make(feature)

        def counted_boolean(*args: Any, **kwargs: Any) -> Any:
            counts["boolean_calls"] += 1
            return original_boolean(*args, **kwargs)

        scene._make_primitive_shape = counted_make
        scene.ops.boolean = counted_boolean
        try:
            scene._evaluate_impl(probe, cache_probe_store)
        finally:
            scene._make_primitive_shape = original_make
            scene.ops.boolean = original_boolean
        replay_counts[label] = counts

    component: dict[str, list[dict[str, float]]] = defaultdict(list)
    response_bytes: list[int] = []
    for index in range(trials):
        width = 46.0 + index * 0.125
        feature = scene.Feature(
            id="box_001",
            type="box",
            params={"size": [width, 20.0, 20.0]},
        )
        cache: dict[str, Any] = {}
        shape = append_profile(
            component,
            "create_box_and_replay",
            lambda f=feature, c=cache: scene._evaluate_impl([f], c),
        )
        append_profile(
            component,
            "unchanged_replay_cache_hit",
            lambda f=feature, c=cache: scene._evaluate_impl([f], c),
        )
        mesh = append_profile(
            component,
            "viewer_tessellation",
            lambda s=shape: tessellate.tessellate_with_faces(s),
        )
        step_path = run_dir / f"component-{index}.step"
        append_profile(
            component,
            "step_write",
            lambda s=shape, p=step_path: geometry.write_shape(s, str(p)),
        )
        glb_path = append_profile(
            component,
            "glb_topology_regeneration",
            lambda p=step_path: regen.regenerate_topology(str(p)),
        )
        manifest = append_profile(
            component,
            "glb_manifest_read",
            lambda p=glb_path: regen.read_bundle_manifest(p),
        )
        payload = {"scene": {"features": [feature.__dict__]}, "mesh": mesh, "manifest": manifest}
        encoded = append_profile(
            component,
            "response_json_encode",
            lambda p=payload: json.dumps(p).encode("utf-8"),
        )
        response_bytes.append(len(encoded))
        export_path = run_dir / f"export-{index}.step"
        append_profile(
            component,
            "step_export",
            lambda s=shape, p=export_path: geometry.write_shape(s, str(p)),
        )

    stage_samples: dict[str, list[float]] = defaultdict(list)
    full_samples: list[float] = []
    project = scene.Project(str(run_dir / "data"), "direct-box")
    project.add_feature("box", params={"size": [45.0, 20.0, 20.0]})

    originals = {
        "evaluate": scene.evaluate,
        "write_shape": geometry.write_shape,
        "regenerate_topology": regen.regenerate_topology,
        "manifest": service._face_manifest,
        "tessellate": tessellate.tessellate_with_faces,
        "save": scene.Project.save,
        "undo": scene.Project._push_undo,
        "glb_step_reload": cadpy_step_artifacts.load_step_scene,
        "glb_mesh": cadpy_generation.mesh_step_scene,
        "glb_topology_extract": cadpy_generation.extract_selectors_from_scene,
        "glb_pack_write": cadpy_generation.export_part_glb_from_scene,
        "glb_validation": cadpy_step_artifacts.validate_step_topology_artifact,
    }

    def wrap(name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        def measured(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                stage_samples[name].append(time.perf_counter() - started)
        return measured

    scene.evaluate = wrap("evaluate", originals["evaluate"])
    geometry.write_shape = wrap("step_write", originals["write_shape"])
    regen.regenerate_topology = wrap("glb_topology_regeneration", originals["regenerate_topology"])
    service._face_manifest = wrap("glb_manifest_read", originals["manifest"])
    tessellate.tessellate_with_faces = wrap("viewer_tessellation", originals["tessellate"])
    scene.Project.save = wrap("scene_json_save", originals["save"])
    scene.Project._push_undo = wrap("history_json_save", originals["undo"])
    cadpy_step_artifacts.load_step_scene = wrap("glb_step_reload", originals["glb_step_reload"])
    cadpy_generation.mesh_step_scene = wrap("glb_mesh", originals["glb_mesh"])
    cadpy_generation.extract_selectors_from_scene = wrap(
        "glb_topology_extract", originals["glb_topology_extract"]
    )
    cadpy_generation.export_part_glb_from_scene = wrap("glb_pack_write", originals["glb_pack_write"])
    cadpy_step_artifacts.validate_step_topology_artifact = wrap(
        "glb_validation", originals["glb_validation"]
    )
    try:
        for index in range(trials):
            started = time.perf_counter()
            project.update_feature("box_001", params={"size": [50.0 + index * 0.125, 20.0, 20.0]})
            payload = service._scene_payload(project)
            encoded = json.dumps(payload).encode("utf-8")
            full_samples.append(time.perf_counter() - started)
            stage_samples["response_json_encode"].append(0.0)
            encode_started = time.perf_counter()
            json.dumps(payload).encode("utf-8")
            stage_samples["response_json_encode"][-1] = time.perf_counter() - encode_started
            response_bytes.append(len(encoded))
    finally:
        scene.evaluate = originals["evaluate"]
        geometry.write_shape = originals["write_shape"]
        regen.regenerate_topology = originals["regenerate_topology"]
        service._face_manifest = originals["manifest"]
        tessellate.tessellate_with_faces = originals["tessellate"]
        scene.Project.save = originals["save"]
        scene.Project._push_undo = originals["undo"]
        cadpy_step_artifacts.load_step_scene = originals["glb_step_reload"]
        cadpy_generation.mesh_step_scene = originals["glb_mesh"]
        cadpy_generation.extract_selectors_from_scene = originals["glb_topology_extract"]
        cadpy_generation.export_part_glb_from_scene = originals["glb_pack_write"]
        cadpy_step_artifacts.validate_step_topology_artifact = originals["glb_validation"]

    evaluate_calls = stage_samples.pop("evaluate")
    stage_samples["evaluate_rebuild"] = evaluate_calls[0::2]
    stage_samples["evaluate_payload_cache_hit"] = evaluate_calls[1::2]

    component_summary = {}
    for name, rows in component.items():
        walls = [row["wall_s"] for row in rows]
        natives = [row["occt_native_s"] for row in rows]
        component_summary[name] = {
            "wall": summary(walls),
            "occt_native": summary(natives),
            "occt_native_fraction_of_median": (
                median(natives) / median(walls) if median(walls) else 0.0
            ),
            "raw": rows,
        }

    return {
        "kind": "direct",
        "trials": trials,
        "peak_rss_bytes": read_rss_bytes(os.getpid()),
        "full_parameter_update": summary(full_samples),
        "stages": {name: summary(values) for name, values in sorted(stage_samples.items())},
        "components": component_summary,
        "replay_work_probe": replay_counts,
        "response_bytes": summary([float(value) for value in response_bytes]),
        "raw": {"full_parameter_update_s": full_samples, "stages_s": stage_samples},
    }


def wait_for_port(proc: subprocess.Popen[bytes], timeout: float = 90.0) -> float:
    started = time.perf_counter()
    while time.perf_counter() - started < timeout:
        if proc.poll() is not None:
            raise RuntimeError(f"service exited before listening with code {proc.returncode}")
        try:
            with socket.create_connection((HOST, PORT), timeout=0.1):
                return time.perf_counter() - started
        except OSError:
            time.sleep(0.02)
    raise TimeoutError(f"service did not listen on {HOST}:{PORT} within {timeout}s")


def post_json(path: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"http://{HOST}:{PORT}{path}",
        data=body,
        headers={"Content-Type": "application/json", "X-Forma-Client": "forma-studio"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120.0) as response:
        data = response.read()
    return json.loads(data), len(data)


def get_bytes(path: str) -> bytes:
    request = urllib.request.Request(f"http://{HOST}:{PORT}{path}", method="GET")
    with urllib.request.urlopen(request, timeout=120.0) as response:
        return response.read()


def http_worker(run_dir: Path, trials: int) -> dict[str, Any]:
    data_dir = run_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    service_log = (run_dir / "service.log").open("wb")
    env = os.environ.copy()
    env.update({"GARY_DATA_DIR": str(data_dir), "GARY_CAD_PORT": str(PORT)})
    proc = subprocess.Popen(
        [str(PYTHON), "-m", "forma_cad.service"],
        cwd=REPO_ROOT,
        env=env,
        stdout=service_log,
        stderr=subprocess.STDOUT,
    )
    cold_add_s = 0.0
    update_samples: list[float] = []
    step_export_samples: list[float] = []
    response_bytes: list[float] = []
    try:
        with RssMonitor(proc.pid) as rss:
            startup_s = wait_for_port(proc)
            started = time.perf_counter()
            add_result, size = post_json(
                "/forma/scene/add",
                {"project": "http-box", "type": "box", "params": {"size": [45.0, 20.0, 20.0]}},
            )
            cold_add_s = time.perf_counter() - started
            if not add_result.get("ok"):
                raise RuntimeError(f"box add failed: {add_result}")
            response_bytes.append(float(size))
            for index in range(trials):
                started = time.perf_counter()
                result, size = post_json(
                    "/forma/scene/update",
                    {
                        "project": "http-box",
                        "id": "box_001",
                        "params": {"size": [50.0 + index * 0.125, 20.0, 20.0]},
                    },
                )
                update_samples.append(time.perf_counter() - started)
                if not result.get("ok"):
                    raise RuntimeError(f"box update failed: {result}")
                response_bytes.append(float(size))
            for _index in range(trials):
                started = time.perf_counter()
                step_bytes = get_bytes("/forma/download?project=http-box&format=step")
                step_export_samples.append(time.perf_counter() - started)
                if not step_bytes.startswith(b"ISO-10303-21"):
                    raise RuntimeError("HTTP STEP export did not return a STEP file")
        peak_rss = rss.peak
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10.0)
        service_log.close()

    return {
        "kind": "http",
        "trials": trials,
        "service_startup_s": startup_s,
        "cold_box_add_s": cold_add_s,
        "parameter_update": summary(update_samples),
        "step_export": summary(step_export_samples),
        "peak_service_rss_bytes": peak_rss,
        "response_bytes": summary(response_bytes),
        "raw": {"parameter_update_s": update_samples, "step_export_s": step_export_samples},
        "service_exit_code": proc.returncode,
    }


def run_child(kind: str, run_dir: Path, trials: int) -> tuple[dict[str, Any], int]:
    output = run_dir / f"{kind}.json"
    run_dir.mkdir(parents=True, exist_ok=True)
    command = [str(PYTHON), str(Path(__file__).resolve()), f"_{kind}", "--run-dir", str(run_dir), "--trials", str(trials)]
    proc = subprocess.Popen(command, cwd=REPO_ROOT)
    with RssMonitor(proc.pid) as rss:
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"{kind} worker failed with code {code}")
    return json.loads(output.read_text()), rss.peak


def orchestrate(run_dir: Path, trials: int) -> dict[str, Any]:
    direct, direct_peak = run_child("direct", run_dir / "direct", trials)
    direct["peak_rss_bytes"] = max(direct.get("peak_rss_bytes", 0), direct_peak)
    http, http_worker_peak = run_child("http", run_dir / "http", trials)
    http["peak_benchmark_worker_rss_bytes"] = http_worker_peak
    result = {
        "schema": 1,
        "headless": True,
        "repo": str(REPO_ROOT),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "run_dir": str(run_dir),
        "direct": direct,
        "http": http,
        "orchestrator_rss_bytes": read_rss_bytes(os.getpid()),
    }
    (run_dir / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def print_result(result: dict[str, Any]) -> None:
    print(json.dumps(result, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("all", "_direct", "_http"), nargs="?", default="all")
    parser.add_argument("--trials", type=int, default=7)
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.trials < 3:
        parser.error("--trials must be at least 3")
    run_dir = args.run_dir or (
        REPO_ROOT / "docs" / "work-orders" / "evidence" / "codex-rust-2026-08-26"
        / time.strftime("run-%Y%m%d-%H%M%S")
    )
    if args.mode == "_direct":
        result = direct_worker(run_dir, args.trials)
        (run_dir / "direct.json").write_text(json.dumps(result, indent=2) + "\n")
    elif args.mode == "_http":
        result = http_worker(run_dir, args.trials)
        (run_dir / "http.json").write_text(json.dumps(result, indent=2) + "\n")
    else:
        result = orchestrate(run_dir, args.trials)
    print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
