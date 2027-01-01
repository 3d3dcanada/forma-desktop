# The document contract

Session A builds this in `forma_cad/document.py` and `forma_cad/service.py`. Session B's screen and session C's tools use it.
Until A3 lands, B uses a mock server that answers exactly these shapes. Add to this file when needed; do not change what is here.

All lengths are millimetres, Z is up, angles are degrees. POST needs the header `X-Forma-Client`, as today. The existing
`/forma/scene/*` routes keep working until both B4 and C7 are done.

## The document

`projects/<name>/scene.json`, version 2:

```json
{
  "version": 2, "name": "bracket", "units": "mm", "rev": 14,
  "bodies": [
    {"id": "b1", "name": "Plate", "color": "#d41820", "visible": true, "locked": false,
     "transform": {"pos": [0,0,0], "rot": [0,0,0]},
     "kind": "features", "features": [ {"id": "box_001", "type": "box", "params": {"size": [60,40,10]}, "mode": "add", "suppressed": false} ]},
    {"id": "b2", "name": "Lid", "kind": "script", "script": "source/lid.py", "entry": "lid", "...": "same common fields"},
    {"id": "b3", "name": "Bought part", "kind": "import", "source": "imports/part.step", "hash": "...", "...": "same common fields"}
  ]
}
```

A feature is what `forma_cad/scene.py` calls a Feature today. A body has at least one feature that adds material.
A version 1 file is one body named after the project, and is upgraded when it is first written. The old file is kept beside it as
`scene.v1.json`. `POST /forma/document/adopt {project, from: ["body-<id>", ...], names, colors, transforms}` copies the studio's
old hidden projects into one document and leaves the originals alone.

## Reading

- `GET /forma/document?project=P` returns `{ok, doc, bodies: [{id, rev, measured: {size, volume}, faces, edges, stats}], canUndo, canRedo}`,
  with `undoes` and `redoes` beside them: the label of the step that each would take back or do again.
  `faces` and `edges` are the entries today's `manifest` holds, one list per body.
- `GET /forma/body/mesh?project=P&body=b1&rev=14&quality=draft|fine` returns `application/octet-stream`: a 4-byte little-endian header
  length, a JSON header padded with spaces to a multiple of 4, then the arrays back to back. The header is
  `{"vertices": n, "triangles": n, "edgePoints": n, "faces": [{"id","first","count"}], "edges": [{"id","first","count"}]}`.
  The arrays are positions (float32 x3), normals (float32 x3), triangle index (uint32 x3), edge polyline points (float32 x3).
  `rev` is the body's own `rev`, so a mesh never changes for the same URL and may be cached forever.

## Changing

`POST /forma/document/op {project, op, body?, args, actor: "person"|"agent", label?, baseRev?}`

| op | args |
|---|---|
| `body.add` | `{name?, color?, transform?, feature: {type, params}}` or `{script, entry}` or `{source}` |
| `body.update` | any of `{name, color, visible, locked, transform}` |
| `body.delete`, `body.duplicate` | `{}` |
| `body.combine` | `{with: ["b2"], mode: "add"|"cut"|"intersect", keep: false}` |
| `body.apart` | `{with: ["b2"]}` or nothing. What was combined into these bodies comes out again, each where it stood. One hole that went through several comes out once |
| `feature.add` | `{type, params, mode?, transform?, target?}` |
| `feature.update` | `{id, params?, transform?, mode?, name?, suppressed?}` |
| `feature.delete`, `feature.reorder` | `{id}`, `{id, before}` |
| `script.set` | `{code}` for a whole script, or `{dimension, value}` for one number in it |
| `undo`, `redo`, `goto` | `{}`, `{}`, `{rev}` |

Success: `{ok: true, rev, changed: [bodyId], removed: [bodyId], bodies: [same entries as reading, changed ones only], step: {rev, actor, label}}`.
Failure: HTTP 200 with `{ok: false, kind, error, hint}` and nothing changed. `hint` is one sentence that says what to do.
A `baseRev` older than the document gives HTTP 409 with the current `rev`. An unknown key anywhere in `args` is a failure that names
the key and lists the allowed ones. One op is one undo step, whoever made it.

## Hearing about changes

`GET /forma/events?project=P` is a server-sent event stream. The studio opens it once per open project.

- `hello {rev}` on connect. If `rev` is newer than what the client holds, it reads the document again.
- `change {rev, actor, label, changed, removed}` after every op, by anyone.
- `progress {job, actor, label, phase: "start"|"running"|"done"|"failed", note?}` while a long build or check runs.
- A comment line every 15 seconds keeps the connection open. A client that reconnects uses `hello` to catch up.

`GET /forma/history?project=P` returns `{ok, steps: [{rev, actor, label, at, bodies}]}`, newest first.

## Checks

`POST /forma/check {project, bodies?, kinds: ["walls","overhang","fit","interference","slice"]}` returns
`{ok, results: [{kind, verdict: "pass"|"fail"|"unknown", summary, places: [{body, at: [x,y,z], value, note}]}], job?}`.
`slice` takes seconds, so it runs as a job and reports through `progress`; every other kind answers in the reply.
`unknown` is used when a check could not be made. It is never reported as a pass.

## Added by session B, 2026-12-22

Nothing above changes. These fill in what the screen needs and the text above leaves open.

- **Frames.** A body's mesh, `faces`, `edges` and `measured` are in the body's own frame, before `transform`. The client applies `transform`,
  so moving a body changes its `transform` but not its body `rev` and never meshes again. `rot` is degrees about the fixed X, then Y, then Z axis through the
  body's own origin, then `pos` is added. `normal` points out of the solid. A `target` in `feature.add` uses the same body frame.
- **Preview.** `POST /forma/document/op` with `preview: true` builds the op and saves nothing: no rev, no undo step, no event. The reply is the usual one, and each entry in
  `bodies` also has `preview: "<token>"`. `GET /forma/body/mesh?project=P&body=b1&preview=<token>` returns that mesh. The service may forget a token after the next few previews.
  A new preview for the same project may cancel an older one that is still building.
- **Op reply.** A reply to an op also has `doc` (the whole document, as reading gives it), `canUndo` and `canRedo`, so the client does not read again after its own change.
- **Several at once.** `op: "batch"` with `args: {ops: [{op, body?, args}, ...]}` makes them in order as one undo step, one rev and one event. When one is refused, none is made.
- **Script sizes.** An entry of a `script` body also has `script: {code, dimensions: [{name, label, value, line}], features: [{id, name, type, line}]}`.
- **Looking back.** `GET /forma/document?project=P&rev=N` returns the document as it was at `rev` N, for every rev that `history` lists. It changes nothing.
  Meshes of an earlier body `rev` keep answering, as "may be cached forever" implies.
- **Rollback.** `body.update` also takes `rollback: "<feature id>" | null`. Features after that one are left out of the build until it is cleared. It is stored on the body.
- **Exact values for measuring.** A `faces` entry with a round surface also has `radius` and `axis: {origin, dir}`. An `edges` entry also has `start` and `end`, and for a circle or arc `radius`, `axis` and `closed`.
- **Projects.** `GET /forma/documents` returns `{ok, projects: [{name, modified, bodies, picture}]}`, newest first, with `modified` in seconds and `picture` a boolean. `body-*` and names
  starting with `_` are not listed. `POST /forma/document/manage {project, do: "create"|"rename"|"duplicate"|"delete", name?}` returns `{ok, name}`. `create` and `duplicate` pick a free name when `name` is taken.
  `POST /forma/document/picture {project, png_b64}` saves a small picture and `GET /forma/document/picture?project=P` returns it.
- **Files in.** `POST /forma/document/import {project, filename, data_b64}` stores the file in the project and adds one body for each solid in it, as one undo step. The reply is the reply of an op.
- **Files out.** `POST /forma/document/export {project, bodies?, format: "step"|"stl"|"3mf"|"glb"|"dxf"|"svg", face?: {body, id}}` returns `{ok, filename, url, bytes}`; `url` is a GET on the same service.
- **Holes.** `feature.add` with `type: "hole"`, `mode: "cut"` and `params {kind: "plain"|"counterbore"|"countersink"|"tapped"|"insert", diameter, depth, cb_diameter?, cb_depth?, cs_diameter?, cs_angle?, size?}`.
  `depth: 0` goes through the whole body. `transform.pos` is the centre on the face, and the hole runs along local -Z after `transform.rot`. `size` is a label such as `"M3"` and does not change the shape.
- **Pattern in a circle.** `feature.add` with `type: "circular_pattern"` and `params {count, angle, origin, axis}`. `angle` is the whole turn in degrees, 360 for all the way round, and `count` includes the first one.
- **Bought parts.** `body.add` with `source: "library/<category>/<file>.step"` adds a copy of that part out of the library `/forma/library` lists.
- **A drawn sketch.** The studio keeps what was drawn in `params._drawing` of a `sketch` step: `{points, curves, rules, next, flips?, through?, plane?, axis?}`, in mm on the sheet. The service only keeps it, as it does with
  every param that starts with an underscore; the shape comes from `profiles`, `op`, `amount` and `angle` alone. Other `profiles` over the API are enough for a pulled sketch: the studio sees it and draws from them. With a turned one (`revolve`), send `_drawing: null` too.
  A sketch without it opens too, drawn from its profiles without rules.
- **A pull that ends at a slanted side** (2026-12-29). `until: {origin, normal}` of a `sketch` step with op `extrude`: a plane, in the same place as `plane`. The side its normal points to stays. `amount` has to reach past it;
  the studio sends 1000 mm or more. `null` takes it away. A side that lies square to the pull needs none: that is a plain `amount`.
- **Send to the slicer.** `POST /forma/document/slicer {project, bodies?}` writes the 3MF that `document/export` writes and opens it in the slicer that is installed, as a program of its own that stays open when FORMA closes.
  It returns `{ok, app, filename}` and starts no slicing and no print. `GET /forma/config` has `slicer: {name}`, or `null` when there is none; the studio shows the button only when there is one.

## Added by session A, 2026-12-22

Nothing above changes. `forma_cad/document.py` answers the document and its files, `forma_cad/checks.py` the checks.

- **`rev` of a body** is a number that belongs to one shape and never to another. Compare it only for equal or not equal: a body from a version 1 file has a large one.
- **`kind` of a refusal**: `bad_input`, `op_failed`, `op_timeout`, `crashed` (a script took its process down), `not_found` (404 on a GET), `conflict` (the 409) and `superseded` (a preview that a newer
  one overtook while it waited: drop it without a message).
- **Locked bodies** refuse every op that changes their shape or place, and `body.delete`. `name`, `color`, `visible` and `locked` still change.
- **Adding a step to an `import` body** turns it into a `features` body whose first step is `{type: "import"}`. `body.combine` does the same to a script body, with its exact shape; undo gives the script back.
- **`body.combine`** puts each other body into the first as one step of type `group`, named after that body, with its own steps in `params._children`.
- **`notes`** on a body (2026-12-29): `[{text?, points: [[x, y, z], ...], out: [x, y, z]}]`, in the body's own measure, set as a whole with `body.update`; an empty list takes them off.
  One point is a word there, more are a line; `out` is the way the side looks. At most 100 on a body, 500 points in a line, 200 letters. Nothing is built anew for them, and they are in no file.
  They stand on the drawing in the view that looks at their side. They come along when a body is joined (`with` names the step) and leave with it again. For an agent: `{"do": "note", "text", "on", "at"?}`.
- **`hole: true`** on a body (2026-12-29): it is there to be cut out of others. It is drawn see-through, and is left out of files, checks and drawings unless it is asked for by its id.
- **Edges** leave out the seam of a round face and the tip of a cone. Their numbers stay those of the kernel, so there can be gaps between them. `edges` in the mesh header lists the same ones.
- **An entry may have `degraded`**: text that says the exact kernel could not make the shape and it is now made of flat facets.
- **`GET /forma/document` may have `warnings`**: what the file holds that FORMA does not know. The project still opens.
- **`progress`** is sent only for work that takes longer than 0.7 s.
- **`document/op` from another program** (the MCP server without the service running) uses the same files and the same lock. An open window hears it within a second.
- **Steps on a script.** `feature.add` on a `script` body takes `hole`, `fillet`, `chamfer`, `shell`, `mirror`, `linear_pattern` and `circular_pattern`, with the same `params`, `target` and `transform` as on a drawn body.
  Each becomes one line of the script, and `name` becomes the comment that ends it. Any other type is refused. A part made with `with BuildPart()` takes no lines; the refusal's `hint` names the numbers that can still be
  changed. A line that does not build, or takes other faces or edges than the ones picked, is refused and the script stays as it was.
- **`check` takes more.** `clearance` is the least gap in mm on each side for `fit` (0.2 when left out). `printer` is `{id}` out of `printers` in `GET /forma/config`, or `{size: [x, y, z]}` for one's own.
  A sixth kind, `room`, says whether each body fits that printer as it stands, turned on the bed if need be. Without `bodies`, every body that is shown is checked.
- **Places of a check** are in the body's own frame, like its faces. `walls`, `overhang` and `room` take the body as `transform.rot` turns it, standing on its lowest point. A place between two bodies also has `other`,
  the second body's id. `value` is mm for `walls`, `fit` and `room`, degrees from upright or the length of a bridge for `overhang`, and mm³ for `interference`. A `fit` that passes also has places: where the gap was measured.
- **`fit`** looks at the sides between which one body holds the other. A lid may rest on the rim of its box. A negative `value` is how much too big the bodies are. Bodies that only rest on each other are `unknown`.
- **`slice`** answers `unknown` at once, with `job` when a slicer is at work. The result of the job comes in the `result` of its last `progress` event, and from `GET /forma/check?project=P&job=<job>`, which returns `{ok, done, result?}`.
- **`GET /forma/config`** has `printers: [{id, name, size: [x, y, z], link}]`, with `own` last and no size, and `printer`, the one used when none is given.
- **`document/export`** without `bodies` writes every body that is shown, each where the document has it. One body gives the file its name, several take the project's. STEP, 3MF and GLB keep each body apart, with its name and
  colour. `dxf` needs `face` and draws that flat face full size in mm, in the layer `CUT`. The `url` stays good until the same file is written again.
- **Holes follow their face.** When `feature.update` changes the sizes or place of a shape, or how far a face was pushed, each later hole in a face that moved goes straight in or out with it, in the same step. The label says so:
  "Changed box, 4 holes moved with it". A place that the caller sends for a hole afterwards, also in the same batch, counts.
- **`restore`** `{rev}` makes the project as it was in that version, as a new step. `goto` moves the place in the history instead, so the steps after it can be redone.
- **Labels** that the service writes say the size: "Added a 5 mm hole, top face", "Rounded 4 edges, 3 mm". A step or body with a name of its own keeps "Added Lug".
- **`GET /forma/health`** has `agentSetup`, the line that connects a person's agent apps to this FORMA. It is only for the person's own screen: it can hold a path of their computer.
- **A script** may take 120 s to build.
- **`document/import`** takes STEP, BREP, STL, 3MF, OBJ, GLB and glTF. 3MF, OBJ and GLB give a body for each object, with its name and colour; an STL gives one for each closed piece. OBJ counts as mm. What a mesh
  file becomes changed on 2026-12-24: see "A scanned shape" at the end.
- **`script.features`** names a step by the comment that ends its line, when it has one. A round solid that is cut away is listed as a `hole`.

## Added by session A, 2026-12-23

- **Sketches and bevels follow too.** What was said of holes now holds for each step after the changed one. A sketch on a face that moved goes with it, and so does what stands on that sketch. A fillet, a chamfer or a push stays on the edge or
  face it was made on, where it used to take the nearest one: the bevel on top of a plate could jump to the bottom. The label says "Changed box, 1 hole and 2 sketches moved with it". Places sent by the caller still count, and nothing moves twice.
- **Send to slicer** takes `slicer` too: one of the names in `slicers` of `GET /forma/config`, which lists all that are installed. Without it the first one opens, the one of `config.slicer`. The answer takes about a second: a slicer that
  closes again at once is an `op_failed` with a `hint`, no slicer at all is `not_found`. A person can choose with `FORMA_SLICER`, the path of a program.
- **Nothing is lost in a cut.** What a cut leaves and what it took have to be the whole again. When the exact kernel gets that wrong, FORMA tries again and then uses the other kernel; the body's `degraded` says so, as before.
- **Hollowing out and bevels are held against what they should measure.** The kernel used to say "done" over a wrong part: a hollow that was not made, a bevel that filled another hole. Now it is made another way, or refused with what does fit; with
  several edges the `hint` names the place of the one that fails. A wall that fills the whole part is refused as `bad_input`.
- **A step can no longer take the service down.** Fillet, chamfer, shell and draft run in a process of their own, 12 s at most, or a quarter of a second per face when that is more. If the kernel crashes there the answer has `kind` `crashed`, and `op_timeout` if it never ends; the document stays as it was.
- **A pull takes any side** (2026-12-29). `pushpull {distance, how}` with one side as `target`, or `{faces: [...]}` for several of one body that all go the same distance. `how` is `follow` (the sides beside it go on as they run, a round
  beside it comes along, a cylinder gets another radius, a round another size) or `straight` (a bar on a flat side, as every pull was before). Left out it is `straight`, so an older step stays what it was. `distance` is out of the material: less than 0 goes in, and a positive one makes a hole
  narrower. What cannot be is `bad_input` with a sentence. Steps on a script take `straight` only through `forma_mcp`.
- **Rounds and bevels exactly where they are wanted** (2026-12-29). `fillet {size, only}` and `chamfer {size, size2 | angle, side, only}`. `only: true` treats just the edges of the `target`; left out, the step runs on along edges that go on without a corner, as every
  older one does. `size2` is the bevel's size on the other side, `angle` (1 to 89 degrees) its lean instead; both together are refused. `side` is a direction: `size` is measured on the side of the edge that looks most that way (left out: up). A size with no room is refused, and the hint says "The trouble is at the edge around (x, y, z)".
- **`without`** with `{faces: [...]}` as `target` takes sides away and the part closes over them: a round of an opened file, a hole, a bump. With `whole: true` all sides of the hole or the bump go that the face belongs to (of a round only itself): one click is enough for a counterbore or a post with a round top. What cannot close is `bad_input`.
- **`feature.update` takes `type`** to turn a `fillet` into a `chamfer` and back; the edges and the size stay. An entry has `by: {face id: {step, edge, at}}`: which step made this side, and which edge of its `target` it was on. A project saved before has no `by` until its body changes.
- **`wall`** on `POST /forma/check`: the least wall in mm, up to 50. Left out it is 1.2.
- **`degraded` stays** with a body for the steps that come after the one that made it.
- **Free-form faces** are called `bspline`, `bezier`, `revolution`, `extrusion` or `offset` in `surfaceType`, and anything else `other`. Files that hold the old long names still find their faces.
- **A sheet has all sizes now**, and `section` of `GET /forma/blueprint` is right: `x=`, `y=` or `z=` and a place in mm, for example `section=x=10`. A plane that misses the part is refused before anything is written. The picture needs no other
  program, so `/forma/blueprint/preview` works on every system.
- **A sheet of a simple part takes 0.3 s**, where it took 4 to 5 s. Some shapes take the kernel seconds for each view: the junction box of the library takes 20 s. What cannot be drawn is a `bad_input` of one sentence. It was a 500 with the usage text of the drawing program.
- **A damaged STEP or BREP file** is a `bad_input` that says so. It is read in a process of its own, for 30 s at most and 5 s more for each MB.
- **`/forma/edit/split`** keeps exact faces, and its answer carries `degraded` when it could not.
- **Committed cuts and joins are checked by a second kernel**, previews are not. So a preview can, once in some hundred parts, differ from what is committed; the committed one counts.
- **STEP files.** FORMA reads and writes balls and cavities that the kernel's own reader turns inside out. In a script nothing changes: `import_step` and `export_step` do it by themselves. Python code outside of FORMA's worker gets the same by
  importing `forma_cad.occt` first.
- **`body.add` with `source: "library/<category>/<file>"`** works. The project keeps a copy under `imports/`, and that is the `source` the document then names; the body has the library's name unless `name` is given.
- **Sheets of a project's bodies.** `GET /forma/blueprint` with `bodies=<ids with commas>` or `bodies=shown` draws those of the document; hidden ones are drawn only when they are named. One body has the sheet to itself, with all of its
  sizes, and stands straight on it even when it leans in the project. `each=1` adds a sheet for every different part in the same PDF, and the same part twice gets one sheet with how many are needed. Up to 40 sheets.
  New words for the title block: `revision` (8 letters) and `by` (60). `section` takes `x`, `y` or `z` alone for the middle of the part. The reply has `sheets: [{title, bodies, pieces, measured}]` and
  `section: {axis, at, from, to}`, where `from` and `to` say how far the cut can go. Without `bodies` and `each` the route works as before.
- **Views are kept** under `.build/views-*` of the project, so the next sheet of the same part (other title, paper, material or revision) does not look at it again.
- **`body.paste {from?, bodies: [{id, rev, transform?}]}`** adds copies of bodies as they were at `rev`, the body's own `rev` in a reply or in the document. `from` is the project they are in; without it, this one. So a paste works after the first one was changed,
  moved or deleted, and from one project into another, with its steps, its script and the files it stands on. The copies are visible and not locked. `changed` holds their ids in the order of `bodies`. One paste is one undo. What is no longer there is a `not_found`.
- **Copies are counted in their names**: "Foot copy", "Foot copy 2", for `body.paste` and `body.duplicate`.
- **Asking a model** (`/forma/ai/generate`, `/forma/ai/edit`, `/forma/ai/from_drawing`). `provider` and `model` say which one, and a provider that is named is the only one: nothing meant for this computer goes to a cloud because this computer does not
  answer. With `project`, `job` and `label` the project's windows hear `progress` while it works: "the model is at work", "the model has written 14 lines", "building it", "the model is mending it, try 2 of 3". **Hanging up stops it**, the model and the
  build too. The project is not changed: whoever asked adds the part.
  A part that builds but is not what the model itself said it would be comes with `doubt`, a sentence about the difference. It was thrown away before. Failures: `no_model` (not there, no key, refused; `error` and `hint` are for a person) and `not_made` (three tries,
  with the last mistake). An empty request is a `bad_input` with status 200, where it was a 400.
- **`OLLAMA_HOST`** is the name of the setting for Ollama's address, the one Ollama itself uses, with or without `http://` and port. `POST /forma/provider/key` still takes `OLLAMA_BASE_URL` and saves it under the new name. Before, the saved address was not used.
- **Ollama is asked for 16,384 tokens of room.** Its own default on a computer without a large graphics card is 4,096, FORMA's instructions are 5,800, so it refused every request.
- **Text on a part.** `feature.add` with `type: "text"`, `mode: "cut"` (engraved) or `"add"` (raised) and `params {text, letter_height 8, depth 0.6, font "plain"|"stencil"|"slab"|"mono"|"script", align "left"|"center"|"right"}`. `text` may have several
  lines, 500 letters in all. `letter_height` is the height of a capital H. `transform.pos` is the middle of the text on the face, measured on the capitals, and `transform.rot` turns it like a hole: local X is the reading direction, +Z points out of the face. A cut goes in
  from the face and an add stands on it. It follows its face when a size changes, as a hole does, and nothing takes its place from the letters. A letter that the typeface has not is a `bad_input`, and the `hint` names one that has it.
  As the first step of a body the letters stand on the workplane. The label says `Engraved the text "FORMA"`.
- **`GET /forma/fonts/<font>.ttf`** is the typeface itself, for a window that shows the text in the letters it will get. The same letters come out on every computer.
- **A mirrored shape** (`transform.mirror`, the `mirror` step) has faces that look out. Since the new kernel a mirrored tool did nothing when it was added and took nearly all of the body when it was cut; and `normal` of the faces of a mirrored body pointed in.
- **Steps on a script, more than above.** `feature.add` on a `script` body also takes `pushpull` and `text`, and a part made with `with BuildPart()` takes every one of these steps too. Its function gets two lines first,
  `body = part.part` and `return body`, and the steps go between them. What is still refused is a part returned from inside an `if` or a loop.
- **The sizes of a step on a script** are numbers at the top of the script, with labels: `hole_diameter = 5  # Hole diameter`. So they are in `script.dimensions`, and `script.set {dimension, value}` changes them. A second
  hole has `hole2_diameter`, "Hole diameter 2". The words of a text are there as `text_words = "FORMA"  # Text`; only `code` changes those.
- **`preview: true` with `feature.add` on a script** shows the step on the part as it is and does not run the script: 20 to 50 ms for a hole or a rounding. The op itself writes the line and builds it, and gives the same shape.
- **`script.dimensions` finds more**: also `width, depth = 40, 30`, and what the function that makes the part starts from, `def plate(width=40)` or `width = 40` in it. A number that a loop goes on with is none.
- **`forma_cad.text.text_on(part, face=, text=, at=(0, 0), height=8, depth=0.6, raised=False, font="plain", align="center", turn=0)`** writes on a flat face of a part in a script, and gives the part with the text on it.
- **`body.split`** `{normal, at | pieces, pins}` cuts a body into pieces with flat cuts. `normal` is the way through the cuts, in the body's own frame. `pieces` (2 to 20, 2 when left out) makes equal ones; `at` is a list of places in mm along `normal`,
  measured from the body's origin. The first piece keeps the body's id; the others are bodies of their own, "Beam, piece 2", each with all the steps of the whole and a `trim` or two after them. It works on drawn, imported and script bodies.
  `pins: {diameter 4, depth, gap 0.2}` gives both sides of each cut the same `hole` steps, `diameter + 2 * gap` wide, and puts a loose pin in them as a body of its own; `{}` takes FORMA's sizes and leaving it out makes none. A cut without room for a pin has none, and the label says so:
  "Split Beam into 3 pieces, with 4 pins". One undo step.
- **`trim`**, a step: `params {origin, normal}` takes away everything on the side of the plane that `normal` points away from. `feature.add` takes it on drawn bodies and on scripts, where it is one line with its size, `CUT_AT = 20  # Cut at`.
- **`preview: true` with any op** answers with the changed `doc`, as before; the studio now reads the new bodies of a preview from it.

## Added after the review, 2026-12-23

- **A build has no time limit.** The 25 s limit is gone: a part takes the time it takes. While it does, `progress` events say which step it is at (`step 3 of 40`).
- **`POST /forma/document/stop {project}`** stops what is being built for that project and returns `{ok, stopped: n}`, `n` being how many builds were stopped. The document stays as it was.
  A real change stops the previews that are still being built; a preview stops nothing.
- **Files a script left.** `GET /forma/document/files?project=P` lists the STEP files in the project's `STEP` folder, and a project in `GET /forma/documents` has `files`, how many there are.
  `body.add` with `source: "STEP/<file>.step"` adds one of them. FORMA never removes or overwrites a file there that it did not write itself.

## Added for the online version, 2026-12-24

- **`GET /forma/makers`** lists the ready-made makers: `{ok, makers: [{id, label, about, words, bodies, sizes, code}]}`. A maker is one script, `forma_cad/makers/<id>.py`, with every size at
  the top and `piece = "..."` saying which body it is; each body of the thing carries the whole script and `# GaryCAD maker: <id>` as its first line. Making or changing one is one `batch` of `body.add` or
  `script.set`, so one undo.
- **The print check** reads the true slope of curved faces and no longer calls the material beside a sharp edge a thin wall.

## A scanned shape, 2026-12-24

- **`kind: "mesh"`** is a body made of the triangles of an STL, 3MF, OBJ or GLB file. Every triangle is kept, in `imports/<name>-<hash>.npz` beside the document. It has `features` like a drawn body, and
  the first is `{type: "mesh", params: {source}}`. The steps before a scan comes in are built exactly and meshed at 0.05 mm; everything after works on triangles with Manifold (`forma_cad/net.py`, `net_steps.py`, `net_hollow.py`).
- **Its entry** has `mesh: {triangles, closed, pieces, empty, crosses}`, no `edges`, and as faces `o1.f1` with `surfaceType: "scan"` (the free form) and the largest flat sides with `surfaceType: "plane"`. `measured.volume` is
  null when it is not closed. The mesh for the screen has at most 500,000 triangles; every tool works on all of them.
- **Steps that work on it:** every shape, `sketch`, `text`, `hole`, `group` with add, cut or intersect; `trim`, `mirror`, the patterns, `shell` (its target is a flat side); and five of its own: `resize {factor: [x, y, z], origin}`,
  `lighten {triangles}`, `mend {crumbs}` (loose bits up to that percentage go), `fill {}`, `hollow {wall, drain}`. `pushpull`, `fillet`, `chamfer` and `draft` are refused with one sentence: "This is a scanned shape. It has no true edges to round."
  The same goes for a STEP or DXF file and a drawing.
- **`body.to_cad`** `{}` turns it into an `import` body with true faces, simplified to about 6,000, and `degraded` says so.
- **`body.combine`** of a CAD body and a scan gives a scan; the CAD body stays whole inside the step `group`, and undo gives both back.
- **`POST /forma/document/import?project=P&filename=F[&packed=gzip][&actor=agent]`** with `Content-Type: application/octet-stream` takes the file as it is, up to 100 MB sent and 250 MB unpacked (`maxImportBytes`, `maxImportUnpacked`
  in `/forma/config`). The older form with `data_b64` still works. The reply is that of an op, with `note` when something had to be mended ("Closed 3 small holes").
- **More than 2,000,000 triangles:** `{ok: false, kind: "heavy", error, hint, label, steps, triangles, lighter, before, after}`. Nothing is in the document yet. `before` and `after` are pictures as data addresses. `batch` with
  `ops: steps` and that `label` brings in the lighter copy.
- **A file that cannot be closed** comes in open: it can be looked at, moved, turned and sized. Everything else says why not.
- **`body.split` with `pins: {pegs: true}`** picks the pegs itself: 5 mm ones in 5.3 mm holes 8.5 mm deep, 3 mm ones where those do not fit (8.5 or 5 mm deep), none where neither does. The label says which: "with 2 pegs", "no room for pegs".
- **`POST /forma/document/export` with `apart: true`** keeps several bodies apart: `format: "stl"` gives a zip with an STL for each, `"3mf"` one file with every body on a plate of its own, as OrcaSlicer, Bambu Studio and PrusaSlicer lay
  plates out on the `printer` that is given (as in `/forma/check`). The pegs of a cut lie down in front of the first piece.
- **The check `stand`**: whether a body stands on something wide enough as it is turned now, and with its weight above it.
- **`reshape`** (Move a Corner), a step for a part whose sides at that place are flat: `params {by: [x, y, z]}` moves every corner of the target the same way, `{to: [[x, y, z], ...]}` gives each its own place, and exactly one of the two
  is given. `target {corners: [{at: [x, y, z]}, ...]}` holds places in the body's own measure, as the shape is before the step. An edge is its two corners, a side all of its own. Sides that cannot stay flat become two that meet in a crease.
  Corners that end on the same place become one, which is how a box gets a roof. A side that would cross itself is refused. When an earlier step changes, the corners go along with the part.
- **`feature.add` with `before: <step id>`** puts the step in before that one, and the later steps find their edges again. The studio uses it for a corner that is rounded: it moves first, and is rounded after that.
- **A pick of the kind `point`** (`id` "x,y,z") is a corner that is touched. `/forma/ai/steps` takes it like a face or an edge.
