"""Shared JSON result contract for GaryCAD's HTTP and agent surfaces (WO-A4)."""
from __future__ import annotations

import math


def error_reason(value) -> str:
    """Keep the useful exception line, never a subprocess traceback as the reason."""
    text = str(value or "operation failed").strip()
    if "Traceback (most recent call last):" in text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        text = lines[-1] if lines else "operation failed"
    return " ".join(text.splitlines())


def result_payload(payload, *, status: int = 200) -> dict:
    """Add status and measurement fields without removing legacy result keys."""
    out = dict(payload) if isinstance(payload, dict) else {"result": payload}
    nested = out.get("result") if isinstance(out.get("result"), dict) else {}
    failures = out.get("errors") or []
    if isinstance(failures, str):
        failures = [failures]
    if out.get("steps_failed"):
        failures = failures + [error for step in out["steps_failed"] for error in step.get("errors", [])]
    reason = out.get("error") or ("; ".join(map(str, failures)) if failures else None)
    out["ok"] = bool(out.get("ok", status < 400 and not reason)) and status < 400 and not bool(reason)
    if not out["ok"]:
        out["error"] = error_reason(reason or f"operation failed (HTTP {status})")
    if "errors" in out:
        out["errors"] = [error_reason(error) for error in failures]
    out.setdefault("measured", nested.get("measured"))
    if out["measured"] is None:
        out.setdefault("measurement_reason", "operation failed before geometry was measured" if not out["ok"] else "not a geometry result")
    else:
        out.pop("measurement_reason", None)
    return out


def measure_shape(shape) -> dict | None:
    """Exact OCCT bounds and solid volume; dimensions are mm and volume is mm3."""
    if shape is None or shape.IsNull():
        return None
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .occt import tight
    box = tight(shape)
    low, high = box[:3], box[3:]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    values = [*low, *high, props.Mass()]
    if not all(math.isfinite(value) for value in values):
        raise ValueError("geometry measurement is not finite")
    return {"size": [round(b-a, 4) for a, b in zip(low, high)],
            "bbox_min": [round(value, 4) for value in low],
            "bbox_max": [round(value, 4) for value in high],
            "volume": round(props.Mass(), 3), "units": "mm", "volume_units": "mm3"}


def measure_mesh(mesh) -> dict:
    """Mesh bounds; open meshes do not have a verified enclosed volume."""
    low, high = mesh.bounds
    closed = bool(mesh.is_watertight)
    valid_volume = bool(mesh.is_volume)
    out = {"size": [round(float(b-a), 4) for a, b in zip(low, high)],
           "bbox_min": [round(float(v), 4) for v in low],
           "bbox_max": [round(float(v), 4) for v in high],
           "volume": round(abs(float(mesh.volume)), 3) if valid_volume else None,
           "watertight": closed, "units": "mm", "volume_units": "mm3", "source": "mesh"}
    if not valid_volume:
        out["volume_reason"] = "mesh is open or has inconsistent winding/orientation; enclosed volume is unverified"
    return out
