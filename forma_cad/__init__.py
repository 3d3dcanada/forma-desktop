"""GaryCAD — direct-manipulation geometry op layer (overlay, not vendored).

Turns viewer gestures (pick a face / edge, drag, choose a tool) into real
OpenCASCADE B-rep operations, re-exports STEP, and regenerates the GLB+topology
sidecar the cad-viewer loads. Runs with NO Claude in the loop — it is driven by
the standalone HTTP service in forma_cad.service.

Modules:
  geometry  — load/save STEP, enumerate faces in kernel order, resolve a
              selector ("o1.f7") or geometric fingerprint to a TopoDS_Face.
  ops       — the B-rep operations (push/pull, booleans, transforms, …).
  regen     — a STEP's picture data and selector tables.
  service   — HTTP API, and the studio's pages.
"""

from .old_names import carry_over as _carry_over

_carry_over()       # before anything reads a setting

from .cadgen_privacy import enforce_privacy as _enforce_privacy  # noqa: E402

_enforce_privacy()
del _carry_over, _enforce_privacy

__all__ = ["geometry", "ops", "regen"]
