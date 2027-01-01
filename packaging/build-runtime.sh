#!/usr/bin/env bash
# GaryCAD — build the portable Python runtime bundled into the desktop app.
#
# Downloads a relocatable CPython (python-build-standalone, Astral-maintained —
# the same builds `uv` ships) into packaging/runtime/<triple>/, installs GaryCAD's
# runtime dependencies into it, prunes dev-only weight, and gates the result by
# running the FULL selfcheck with the bundled interpreter.
#
# Usage:  packaging/build-runtime.sh [target-triple]
#         (default x86_64-unknown-linux-gnu; the CI matrix passes its own)
# Output: packaging/runtime/<triple>/python/…  (gitignored; consumed by desktop/)
set -euo pipefail
# WO-A1: apply the same policy while building and testing the bundled runtime.
export CAD_TELEMETRY=0 CADGEN_TELEMETRY=0 DO_NOT_TRACK=1 CAD_UPDATE_CHECK=0 GARY_TELEMETRY_HARD_DISABLE=1

TRIPLE="${1:-x86_64-unknown-linux-gnu}"
PYVER="${GARY_PY_VERSION:-3.12}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/packaging/runtime/$TRIPLE"

# HERMETIC: never let the bundled python see the building user's ~/.local
# site-packages — the installed app must not depend on the host environment.
# (The desktop shell sets the same var at runtime.)
export PYTHONNOUSERSITE=1
# Windows runners: selfcheck prints unicode (→, Ø); the cp1252 console chokes.
export PYTHONUTF8=1

echo "[runtime] target=$TRIPLE python=$PYVER out=$OUT"
mkdir -p "$OUT"

# 1) Fetch the relocatable CPython via uv (verified download, per-platform).
if [ ! -x "$OUT/python/bin/python3" ] && [ ! -x "$OUT/python/python.exe" ]; then
  UV_PYTHON_INSTALL_DIR="$OUT/uv-pythons" uv python install "$PYVER"
  # uv installs to a versioned dir (cpython-3.12.x-<platform>); normalize to python/
  SRC="$(find "$OUT/uv-pythons" -maxdepth 1 -type d -name 'cpython-*' | head -1)"
  [ -n "$SRC" ] || { echo "[runtime] FATAL: uv produced no cpython dir"; exit 1; }
  rm -rf "$OUT/python"
  mv "$SRC" "$OUT/python"
  rm -rf "$OUT/uv-pythons"
fi
PYBIN="$OUT/python/bin/python3"
[ -x "$PYBIN" ] || PYBIN="$OUT/python/python.exe"   # windows layout
"$PYBIN" --version
# uv marks its pythons externally-managed (PEP 668). This copy is OUR app runtime,
# not a system python — drop the marker so pip can populate it.
find "$OUT/python" -name "EXTERNALLY-MANAGED" -delete 2>/dev/null || true

# 2) Install GaryCAD's runtime deps INTO the bundled python (its own pip — no venv,
#    no editable installs: the vendored cad package goes in as a real one, and its extra brings
#    build123d + OCCT without VTK; bd_warehouse brings the modelled fasteners).
"$PYBIN" -m pip install --no-cache-dir --upgrade pip >/dev/null
grep -vE '^(-e|#)' "$ROOT/requirements-lock-linux.txt" > "$OUT/pins.txt"      # the versions the tests ran with
cd "$ROOT"   # Git Bash on Windows turns /d/a/... into D:/a/..., but not when [build123d] hangs on it
"$PYBIN" -m pip install --no-cache-dir -c "$OUT/pins.txt" \
  "./packages/cad[build123d]" "build123d==0.13.0" "bd_warehouse==0.4.0" scipy \
  "mcp>=1.27.0,<2.0.0" ezdxf httpx trimesh fast-simplification numpy manifold3d rtree networkx PyYAML

# 3) Prune dev-only weight from the runtime.
SITE="$("$PYBIN" -c 'import sysconfig;print(sysconfig.get_paths()["purelib"])' | tr -d '\r')"
echo "[runtime] site-packages: $SITE"
# This hook makes every Python here load build123d lazily, which can lose a part's place (forma_cad/cadgen_privacy.py).
rm -f "$SITE/cad.pth" "$SITE/cad.start"
STDLIB="$("$PYBIN" -c 'import sysconfig;print(sysconfig.get_paths()["stdlib"])' | tr -d '\r')"
rm -rf "$STDLIB/test" "$STDLIB/idlelib" "$STDLIB/turtledemo" 2>/dev/null || true
# 130 MB: the libraries' own tests and typing stubs, sympy (build123d asks for it and never imports it) and jedi
# (IPython's completion at a prompt, which it does without).
find "${SITE:?}" -type d \( -name tests -o -name test \) -prune -exec rm -rf {} +
find "${SITE:?}" -name '*.pyi' -delete
rm -rf "${SITE:?}"/{sympy,mpmath,jedi}
# 85 MB: pictures of wood and metal. GaryCAD's files have plain colours, so small ones of the same colour do.
"$PYBIN" - "$SITE/threejs_materials/pbr_properties/_assets" <<'PY'
import sys
from pathlib import Path
from PIL import Image
for file in Path(sys.argv[1]).rglob("*.png"):
    with Image.open(file) as image:
        small = image.resize((32, 32), Image.Resampling.BOX) if max(image.size) > 32 else None
    if small:
        small.save(file)
PY
find "$OUT/python" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true

# 4) GATE: the bundled interpreter must pass GaryCAD's full selfcheck from the repo.
echo "[runtime] running selfcheck with the bundled runtime…"
( cd "$ROOT" && "$PYBIN" -m forma_cad.selfcheck ) || { echo "[runtime] FATAL: bundled selfcheck failed"; exit 1; }

echo "[runtime] OK — size: $(du -sh "$OUT/python" | cut -f1)"
