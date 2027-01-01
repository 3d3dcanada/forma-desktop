# Vendored upstream — CAD Skills

GaryCAD's CAD core is a vendored snapshot of **text-to-cad** ("CAD Skills", MIT, Thompson Labs Inc.).
We track it as a soft fork: upstream-owned paths are refreshed wholesale from a pinned commit;
the 3D3D overlay is ours and is never touched by a refresh.

## Pinned upstream

- Repo: https://github.com/amywork777/text-to-cad-upstream, branch `studio-base`
  (a mirror of https://github.com/earthtojake/text-to-cad; the package is `cad` on PyPI)
- Commit: `e54b6793829165567a5a1030a6c7cb87c3590240`, `cad` 0.11.30
- Vendored: 2026-12-22
- Before that: tag `v0.7.17`, package `cadgen`, OCCT 7.9

It runs on build123d 0.13.0 and OCCT 8.0 (`cadquery-ocp-novtk` 8.0.1.1.0, without VTK), with
`bd_warehouse` 0.4.0.

## Upstream-owned paths (refresh wholesale; do not hand-edit)

- `skills/`
- `packages/cad/`
- `AGENTS.upstream.md`, `README.upstream.md`, `CONTRIBUTING.md`

Upstream's root `scripts/` (its own tests, releases and benchmarks), apps, viewer sources, docs and
plugin distributions are not vendored. `packages/cad` also holds upstream's server (`cad_server`) and
MCP server (`cad_mcp`). They are kept so that the folder is exactly upstream's, and GaryCAD refuses to
import them.

`overlay/upstream_tools/` has two tools from v0.7.17 that upstream dropped and GaryCAD uses:
`mold_tool.py` and `download_step_part.py`, unchanged. They are GaryCAD's now.

## GaryCAD overlay

`forma_cad/`, `forma_mcp/`, `nim/`, `overlay/`, `domains/`, `studio/`, `desktop/`,
`dev.sh`, `scripts/`, `packaging/`, dependency files and this document are GaryCAD-owned.

## How to refresh from upstream

1. Get the exact commit into a staging folder, without its LFS files.
2. Delete `skills/` and `packages/cad/` here and copy upstream's in whole. Copy upstream's AGENTS and
   README into their `.upstream.md` names and CONTRIBUTING directly.
   `diff -rq` of both folders against the staging folder must print nothing.
3. Read upstream's `packages/cad/pyproject.toml` for the build123d and OCCT it needs, and bring
   `requirements.txt` and `requirements-lock-linux.txt` in line.
4. Run all test suites and selfcheck. `forma_mcp/tests/test_telemetry_disabled.py` proves that a build,
   an inspection, an export and a picture open no connection: read what is new in `cad_server/analytics.py`,
   `cad/_internal/` and every place that starts a process, and extend it.
5. Build the same parts on the old and the new kernel and compare size, volume, faces and solids.
6. Fix interface drift only in the overlay. Update this pin and evidence.

## Overlay interface at 0.11.30

GaryCAD uses the library, never the server. `forma_cad/cadgen_privacy.py` refuses `cad_server` and
`cad_mcp` at import, and makes a decorated model (`@model`, `@step`) build in the process it is called
in, so nothing is started and nothing is sent.

- `forma_cad/occt.py`: the OCCT names that changed with version 8, and measuring a box.
- `forma_cad/worker.py`: builds a script, a plain `gen_step()` or a model of the library.
- `forma_cad/exchange.py` and `step_in.py`: reading and writing files, with names and colours.
- `forma_cad/regen.py`: the picture data and the exact selector tables of a STEP file, under
  `<STEP-dir>/__forma__/models/<file.step>/`. The source's SHA256 makes a stale one invalid.
- `forma_cad/cadgen_cli.py`: the same from a command line.

The package puts a hook (`cad.pth`) into every Python of its environment that makes `import build123d`
lazy. With `bd_warehouse` imported before build123d, `with Locations(...)` was then ignored and a part
came out in the wrong place without an error. `cadgen_privacy.py` takes the hook out of GaryCAD's
processes and the setup scripts delete the file.

Two faults of OCCT 8.0 to know: `BRepBndLib.AddOptimal` can report a free-form shape smaller than it is
(OCCT issue 1604), so sizes come from `cad.engine.kernel.bounds.optimal_box`; and a sweep with a second
parallel guide wire distorts its profile (build123d issue 1474), so GaryCAD's own sweeps use none.

---

# Front end: started from SketchForge-3D, in `studio/`

`studio/` began as [SketchForge-3D](https://github.com/Formsmith746/SketchForge-3D) at `9d2ec76` (v0.9.0, 2026-08-02), taken while it was under the MIT
licence, and has been rewritten since. Upstream changed to AGPL-3.0 at `a42922c4` on 2026-08-10. Nothing later than `9d2ec76` was taken, and nothing later is pulled in.
`studio/LICENSE` keeps the MIT text and copyright. The engine, `forma_cad` on port 4193, decides all geometry; what the two say to each other is in `docs/CONTRACT.md`.
