"""GaryCAD's stable whole-shape mesh and selector artifact.

GaryCAD's clients pick by face and edge number: a GLB whose triangles are grouped by
face in kernel order, and beside it the exact facts of every face and edge.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import wraps
import threading
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

FINE_MESH_TOLERANCE = 0.02
FINE_MESH_ANGULAR_TOLERANCE = 0.06
SCALE_TOLERANCE_ABOVE_MM = 200.0


# OCCT and artifact replacement are shared by the HTTP server's worker threads.
_ARTIFACT_LOCK = threading.RLock()


def _serialized(function):
    @wraps(function)
    def guarded(*args, **kwargs):
        with _ARTIFACT_LOCK:
            return function(*args, **kwargs)
    return guarded


@dataclass
class TopologyBundle:
    manifest: dict
    buffers: dict


@contextmanager
def preserve_artifacts(step_path: str):
    """Restore the previous STEP and render package if writing or tessellation fails."""
    step = Path(step_path)
    package = render_package(step)
    with tempfile.TemporaryDirectory(prefix='garycad-regen-backup-') as tmp:
        saved_step, saved_package = Path(tmp) / 'part.step', Path(tmp) / 'package'
        if step.is_file():
            shutil.copy2(step, saved_step)
        if package.is_dir():
            shutil.copytree(package, saved_package)
        try:
            yield
        except Exception:
            if saved_step.exists():
                shutil.copy2(saved_step, step)
            else:
                step.unlink(missing_ok=True)
            shutil.rmtree(package, ignore_errors=True)
            if saved_package.exists():
                shutil.copytree(saved_package, package)
            raise


def render_package(step_path: str | Path) -> Path:
    step = Path(step_path).resolve()
    return step.parent / '__forma__' / 'models' / step.name


@_serialized
def topology_glb_path(step_path: str | Path) -> Path | None:
    step = Path(step_path).resolve()
    package = render_package(step)
    glb = package / 'topology.glb'
    if not glb.is_file():
        return None
    try:
        recorded = json.loads((package / 'selector.json').read_text())
        if (recorded['manifest']['source']['sha256'] == _digest(step)
                and recorded.get('glb_sha256') == _digest(glb)):
            return glb
    except (OSError, ValueError, KeyError):
        pass
    return None


def _digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@_serialized
def regenerate_topology(step_path: str, *, mesh_tolerance=FINE_MESH_TOLERANCE,
                        mesh_angular_tolerance=FINE_MESH_ANGULAR_TOLERANCE) -> Path:
    """Write a coherent whole-shape GLB and exact selectors in millimetres."""
    import math
    import numpy as np
    import trimesh
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from forma_cad import bodies, geometry, tessellate
    from forma_cad.occt import tight

    step = Path(step_path).resolve()
    shape = geometry.load_shape(str(step))
    measured = bodies.measure_shape(shape)
    lower, upper = measured['bbox_min'], measured['bbox_max']
    diagonal = math.dist(lower, upper)
    if mesh_tolerance is None or diagonal > SCALE_TOLERANCE_ABOVE_MM:
        mesh_tolerance = max(diagonal * 0.0003, 0.02)
        mesh_angular_tolerance = 0.35
    mesh_data = tessellate.tessellate_with_faces(
        shape, linear_tol=mesh_tolerance,
        angular_tol=mesh_angular_tolerance or FINE_MESH_ANGULAR_TOLERANCE)
    faces, edges = geometry.enumerate_faces(shape), geometry.enumerate_edges(shape)
    if len(faces) != len(mesh_data['faces']):
        raise RuntimeError('The kernel and the GaryCAD mesh disagree on the number of faces')
    face_rows = []
    for face, drawn in zip(faces, mesh_data['faces']):
        box = tight(face.face)
        face_rows.append([f'o1.f{face.ordinal}', face.ordinal, face.surface_type, face.area, list(face.center),
                          list(face.normal) if face.normal else None, {'min': list(box[:3]), 'max': list(box[3:])},
                          drawn['triangleStart'], drawn['triangleCount']])

    edge_rows = []
    buffers = {'edgePositions': [], 'edgeIndices': [], 'edgeIds': []}
    for number, edge in enumerate(edges):
        curve = BRepAdaptor_Curve(edge.edge)
        start, stop = curve.FirstParameter(), curve.LastParameter()
        count = 1 if edge.curve_type == 'line' else min(512, max(16, int(edge.length / max(mesh_tolerance * 10, 0.1))))
        offset = len(buffers['edgePositions']) // 3
        segment_start = len(buffers['edgeIds'])
        for i in range(count+1):
            point = curve.Value(start + (stop-start) * i/count)
            buffers['edgePositions'].extend([point.X(),point.Y(),point.Z()])
            if i:
                buffers['edgeIndices'].extend([offset+i-1,offset+i])
                buffers['edgeIds'].append(number)
        edge_rows.append([f'o1.e{edge.ordinal}', edge.ordinal, edge.curve_type, edge.length, list(edge.center),
                          segment_start, count])
    manifest = {
        'bbox': {'min': list(lower), 'max': list(upper)},
        'stats': {'solidCount': len(geometry.connected_solids(shape)),
                  'faceCount': len(face_rows), 'edgeCount': len(edge_rows)},
        'tables': {
            'faceColumns': ['id', 'ordinal', 'surfaceType', 'area', 'center', 'normal', 'bbox', 'triangleStart', 'triangleCount'],
            'edgeColumns': ['id', 'ordinal', 'curveType', 'length', 'center', 'segmentStart', 'segmentCount']},
        'faces': face_rows, 'edges': edge_rows, 'measured': measured,
        'source': {'path': str(step), 'sha256': _digest(step)},
    }

    positions = np.asarray(mesh_data['positions'], dtype=np.float32).reshape((-1,3))
    normals = np.asarray(mesh_data['normals'], dtype=np.float32).reshape((-1,3))
    mesh = trimesh.Trimesh(vertices=positions,
        faces=np.arange(len(positions)).reshape((-1,3)),
        vertex_normals=normals, process=False)
    package = render_package(step)
    package.mkdir(parents=True, exist_ok=True)
    # Stage every file before replacing the pair. Callers wrap edits in preserve_artifacts.
    with tempfile.TemporaryDirectory(prefix='.build-', dir=package.parent) as tmp:
        stage = Path(tmp)
        (stage/'topology.glb').write_bytes(trimesh.exchange.gltf.export_glb(mesh))
        (stage/'selector.json').write_text(json.dumps({'manifest':manifest,'buffers':buffers,
            'glb_sha256': _digest(stage/'topology.glb')}))
        for name in ('topology.glb','selector.json'):
            (stage/name).replace(package/name)
    return package/'topology.glb'


def _step_for(path: Path) -> Path:
    if path.suffix.lower() in ('.step','.stp'):
        return path
    if path.name.startswith('.') and path.name.endswith('.step.glb'):
        return path.parent / path.name[1:-4]
    if path.name == 'topology.glb':
        return path.parent.parent.parent.parent / path.parent.name
    if path.is_dir() and path.parent.name == 'models':
        return path.parent.parent.parent / path.name
    if path.suffix == '.glb' and path.parent.name == 'components':
        return path.parent.parent.parent.parent.parent / path.parent.parent.name
    return path


@_serialized
def read_bundle(path: str | Path) -> TopologyBundle:
    """Read selectors, rebuilding absent or stale geometry rather than serving old faces."""
    step = _step_for(Path(path).resolve())
    package = render_package(step)
    payload = None
    try:
        payload = json.loads((package/'selector.json').read_text())
    except (OSError, ValueError):
        pass
    if payload is None or topology_glb_path(step) is None:
        regenerate_topology(str(step))
        payload = json.loads((package/'selector.json').read_text())
    return TopologyBundle(payload['manifest'], payload['buffers'])


def read_bundle_manifest(path: str | Path) -> dict:
    return read_bundle(path).manifest
