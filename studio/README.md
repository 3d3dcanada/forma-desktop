# GaryCAD studio

The window of GaryCAD: a Next.js and three.js front end for the one document that people and agents change together. All geometry comes from the GaryCAD service. There is no CAD kernel in the browser.

- `apps/web/src/doc`: the document, the service it comes from, and what each kind of feature is called
- `apps/web/src/view`: the 3D view, without React. It draws a frame only when something changed
- `apps/web/src/tools`: one class for each command that has choices, such as Fillet or Pattern
- `apps/web/src/sketch`: flat drawings, the rules that hold them, and the solver
- `apps/web/src/measure`: distances, angles and areas on the part
- `apps/web/src/ui`: the window around the part. `studio.css` holds every colour and size once, for the dark and the light look

```bash
npm install
npm run dev            # http://127.0.0.1:3000, with the service on port 4193 or at GARY_SERVICE_URL
npm run ci             # types, unit tests, the export, and the speed limits in a real browser
npm run export         # plain files in apps/web/out, which the service and the desktop package use
npm run test:browser   # opens the export in Chromium, against the stand-in service in tests/mock-forma.mjs (about 20 minutes)
```

With `GARY_SERVICE_URL=http://127.0.0.1:4193` the browser tests run against a real service. Give it an empty data folder: `buttons.browser.ts` deletes every project it finds.
`GARY_CHROMIUM_EXECUTABLE` names the browser when it is not found.

`scripts/add-pictures.py` draws the pictures of the Add list again after a shape or a part is added.
`scripts/maker-pictures.mjs` takes those of the makers in the studio itself, on its print bed.

GaryCAD's studio began as a copy of [SketchForge](https://github.com/Formsmith746/SketchForge-3D) at its last MIT version. `LICENSE` is that licence. SketchForge is AGPL-3.0 since then: never copy newer code from it.
