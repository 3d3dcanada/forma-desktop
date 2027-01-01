# Code from other projects

One row per source. Full licence texts stay with the copied files. Vendored folders are described in `VENDOR.md`.

| What | From (repo and commit) | Licence | Where it lives here | What we changed |
|---|---|---|---|---|
| Inter typeface, variable font | rsms/inter, npm package `@fontsource-variable/inter` 5.3.2 | OFL-1.1 | `studio/node_modules/@fontsource-variable/inter`, shipped in the studio's built files | nothing |
| View cube | Fennec-hub/three-viewport-gizmo, npm package 2.2.0 | MIT | `studio/node_modules/three-viewport-gizmo`, shipped in the studio's built files | nothing |
| CAD library `cad` 0.11.30 and the agent skills | [text-to-cad](https://github.com/amywork777/text-to-cad-upstream) e54b679 | MIT | `packages/cad`, `skills` | nothing |
| Mould and part search tools | [text-to-cad](https://github.com/earthtojake/text-to-cad) a6b4a2f (v0.7.17) | MIT, `overlay/upstream_tools/LICENSE` | `overlay/upstream_tools` | nothing |
| Hidden-line views of a drawing | [text-to-cad](https://github.com/earthtojake/text-to-cad) a6b4a2f (v0.7.17), `cadgen/eng_drawing` | MIT, `overlay/upstream_tools/LICENSE` | `overlay/blueprint/scripts/blueprint/projection.py` | Rewritten for one body and FORMA's sheets |
| Hints for common build123d mistakes | [build123d-mcp](https://github.com/pzfreo/build123d-mcp) 76ff47e, `src/build123d_mcp/tools/repair_hints.py` | Apache-2.0, `forma_mcp/licences/build123d-mcp.txt` | `forma_mcp/explain.py` | Rewritten for FORMA: the approach and several hints are kept, wording and patterns changed, line and reason added |
| Ready parts, 2,295 STEP files | [step.parts](https://github.com/earthtojake/step.parts) c8616cd125a52ec820cf548440c3842f17f82486 | MIT, `domains/marine/parts/LICENSE-step.parts.txt` | `domains/marine/parts`, shipped in the app, in the online version and in the `garycad-parts` package | Files sorted into folders with our own manifest; 349 that do not measure as they are named were taken out; 3D3D's own parts lie beside them in `3d3d/` and are never shipped |
| Hole sizes for screws, ISO and inch | [text-to-cad](https://github.com/amywork777/text-to-cad-upstream) e54b679, `packages/ui/src/renderers/xbf/edit/holeSizes.js` | MIT, `packages/cad/LICENSE` | `studio/apps/web/src/doc/screws.ts` | Rewritten in TypeScript with FORMA's names; heat-set inserts added from `domains/marine/data` |
| DejaVu Sans, the letters on drawings | dejavu-fonts 2.37, as shipped with matplotlib 3 | Bitstream Vera and public domain, `forma_mcp/licences/DejaVuSans.txt` | `forma_mcp/fonts/DejaVuSans.ttf` | nothing |
| Letters for text on parts: Barlow, Allerta Stencil, Zilla Slab, IBM Plex Mono, Leckerli One | npm packages `@expo-google-fonts/barlow`, `allerta-stencil`, `zilla-slab`, `leckerli-one` 0.4.1 and `ibm-plex-mono` 0.4.2 | OFL-1.1, `forma_cad/fonts/*-OFL.txt` | `forma_cad/fonts` | nothing |
| Filled and hatched section cuts | [three-cad-viewer](https://github.com/bernhard-42/three-cad-viewer) bfa649a, `src/scene/clipping.ts` and `src/rendering/clip-style.ts` | MIT, `studio/licences/three-cad-viewer.txt` | `studio/apps/web/src/view/Section.ts` | Rewritten for one plane, for bodies that move while they are cut, and for a line around the cut taken from the triangles |
