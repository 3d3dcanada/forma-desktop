# GaryCAD — desktop packaging

GaryCAD ships as a real desktop app: a **Tauri 2** shell (own window, app-manager icon)
supervising the **Python OCCT backend**, bundled as a portable CPython runtime.
Lifecycle law: **the window IS the app** — launch spawns the backend, closing the
window SIGTERMs the whole process group. No tray icon, no background daemon.

## Layout
- `packaging/build-runtime.sh <triple>` — builds the portable runtime into
  `packaging/runtime/<triple>/python/` (gitignored):
  python-build-standalone 3.12 (via `uv`) + GaryCAD's deps, **hermetic**
  (`PYTHONNOUSERSITE=1`), OCP on the **cadquery-ocp-novtk** flavor (VTK pruned,
  ~800 MB saved → ~920 MB runtime). Gate: full `forma_cad.selfcheck` must pass
  with the bundled interpreter.
- `desktop/src-tauri/` — the shell. Resources = the runtime + `forma_cad/ nim/
  overlay/`, `packaging/public-domains/` as `domains/`, + the studio static export. Writable data goes to the OS
  app-data dir (`GARY_DATA_DIR`), e.g. `~/.local/share/ca.3d3d.forma`.
- Our release build: Win/mac/Linux/Intel-mac CI matrix. Installers
  attach to a **draft release**, not to Actions artifacts: artifact storage has a
  quota that only recalculates every 6-12 hours, and hand-publishing artifacts is
  how v1.1.0 shipped one installer out of four.

## Build (any OS, two commands)
```bash
cd studio && STATIC_EXPORT=true npm run export && cd ..   # UI (if changed)
packaging/build-runtime.sh                                 # portable backend
cd desktop && npx --yes @tauri-apps/cli@^2 build           # installers
```
Artifacts: `desktop/src-tauri/target/release/bundle/` — `deb/*.deb`,
`appimage/*.AppImage` (Linux), `dmg/` (macOS), `msi|nsis/` (Windows).

⚠️ **The UI export must land in `studio/apps/web/out/`.**
`next.config.ts`, `tauri.conf.json`, and `forma_cad/service.py` use that same
source path so a successful build cannot hide a missing desktop or service UI.
If you skip the export step, an old export on disk still gets bundled and the
installer silently ships a stale UI. CI gates on the export's `index.html` for
exactly that reason; there is no such gate on a local build.

## Platform notes
- **Linux**: builds fully on this machine (webkit2gtk-4.1 + poppler-utils are deb
  dependencies). Installing the .deb registers GaryCAD in the app manager.
  **Known issue**: the AppImage target fails in linuxdeploy on the ~1 GB bundled
  runtime (targets set to `deb` only for now); revisit with linuxdeploy verbose
  logs or `appimagetool` directly if a portable single-file build is wanted.
- **Windows/macOS**: Tauri cannot cross-compile — build on that OS or run the CI
  workflow after pushing. `build-runtime.sh` is written to be triple-parameterized;
  the Windows pass runs under git-bash (validate on first CI run).
- **Signing** (not yet): unsigned macOS builds need right-click-Open /
  Gatekeeper approval; unsigned Windows builds show SmartScreen warnings.
- **Dev**: `dev.sh` unchanged. Shell dev-mode: `GARY_DEV_ROOT=$(pwd) npx tauri dev`
  from `desktop/` runs against the repo + `.venv` instead of bundled resources.
- Pictures and drawings are made without a browser. PrusaSlicer is optional; print-check reports
  when slicing is unavailable.
