#!/bin/sh
# Starts the GaryCAD of this clone. .mcp.json uses it, so it must work from any folder and on a new clone.
cd "$(dirname "$0")/.." || exit 1
for python in .venv/bin/python .venv/Scripts/python.exe; do
  [ -x "$python" ] && exec "$python" -m forma_mcp "$@"
done
if command -v uv >/dev/null 2>&1; then
  exec uv run --no-project --with-editable . python -m forma_mcp "$@"
fi
echo "GaryCAD needs its Python packages. Install uv (https://docs.astral.sh/uv/), or make .venv as INSTALL.md says." >&2
exit 1
