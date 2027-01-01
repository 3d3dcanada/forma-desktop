# Using GaryCAD

GaryCAD runs on your own computer: no account, no subscription. The first start offers "Show me how", which makes a part with
you in five steps. Everything below is also under **Search commands** (Ctrl+K), with its key.

## The view
Drag on empty space to turn, right-drag to move, wheel to zoom. **0** shows everything, **1** to **6** look from one side, **9** is
the first view again. The cube in the corner does the same.

## Making a part
1. **Add** a shape, or a ready part: screws, nuts, bearings, gears and 2,300 more. Its sizes stand on the left and stay editable.
   **Makers** come first in Add: a drawer bin and its base plate, a box with a lid, a jar, a hinge, a bracket and a knob. Fill in
   your sizes, and change them later with **Change sizes**; parts that belong together change together.
2. **Sketch** on the workplane or on a flat face, and pull the outline up or cut it away.
3. Click a face or an edge, then **Push/Pull**, **Hole**, **Text**, **Fillet**, **Chamfer** or **Shell**. Drag, or type a number.
   A number box takes sums and units: `25+0.4`, `1 1/2 in`.
4. **Combine** joins bodies, cuts one with another, or keeps what they share. **Split** cuts a part that is too big for the printer,
   with pins to line the pieces up.
5. Every step is kept. Ctrl+Z goes back, and an earlier step can be changed later. A long build says what it is doing and can be stopped.

## Working with an agent
**Agent** shows the one line that connects your agent app. You and the agent work on the same project, each change shows at once, and
either of you can undo it. A part made by code keeps its named sizes, so you can change one by hand.

## Getting it out
- **Check** looks for thin walls, overhangs, overlaps, gaps and parts that do not fit your printer.
- **Export** saves 3MF, STEP, STL, GLB and DXF. **Print it myself** opens your slicer. **Get it printed** saves the files and opens the
  page where 3D3D prints them; nothing leaves your computer until you press Send on that page.
- **Drawing** makes the engineering sheet as PDF and DXF.

## Checking the geometry before it breaks (WO-126)

Two MCP tools answer the questions that used to be found out from a broken STL:

- `gary_lint(path)` on a STEP or a mesh reports **coincident** planar faces (two bodies on the
  same plane and overlapping — a boolean there makes a zero-thickness sliver; overlap them by
  0.5 mm or hold them 0.5 mm apart), **below_floor** (a body reaching under the deck plane), and
  **thin_wall** (measured by ray cast, with the bbox of where the thinnest readings are). Run it
  *before* the boolean. `gary_scene_add` runs the coincidence half automatically and returns the
  findings on the response; `gary_generate` and `gary_pipeline` lint the result they wrote.
- `gary_min_wall(path, around="x,y,z", dia=20)` measures wall thickness at one place: min, p05,
  median, max, and `hit_bbox`. Use it on the rock around a socket, the wall beside a bore, the web
  under a boss.

Neither ever blocks a build. They return findings; you decide.

## Implicit surfaces (WO-127)

Anything organic — a rock face, a hull, a grip — used to be made by moving each vertex of a mesh
out along its own normal. That method **cannot be made safe**: wherever the displacement exceeds
the local feature size the surface passes through itself, and the mesh stops being a solid. It
cost three of the nine failure classes on one night.

`forma_cad.sdf` builds the same shapes as a level set instead, which cannot fold — the surface
is wherever a scalar field crosses zero, and Marching Tetrahedra produces a manifold by
construction.

```python
from forma_cad import fields, sdf
rock = sdf.union(sdf.box((200, 180, 90), center=(0, 0, 45)), sdf.convex_hull(TOE_POINTS))
rock = sdf.displace(rock, fields.strata(seed=5, ramp=0.5), amp=2.5)
man, report = sdf.extract(rock, bounds=((-150, -70, 0), (75, 150, 100)), edge_length=1.8,
                          feature_radius=8.0, lambda_min=7.5, amp_max=2.5)
```

`displace(sdf, field, amp)` is `sdf(p) - amp(p)*field(p)`: a positive field pushes the surface
OUT, and `amp` may be a number or a function of position.

**Two rules, and `extract` checks them when you declare them:**

1. **Amplitude below the feature radius.** A displacement larger than the smallest wall or
   collar the shape has will pinch the body in two. `extract` raises `SdfIslands` naming every
   island's bbox rather than handing back a part with a chunk missing.
2. **Edge length at most a third of the shortest wavelength.** Coarser than that and the field
   aliases: the terraces come out as noise.

Every mesh part goes through `forma_cad.meshcheck.round_trip`, which writes a binary STL, reads
it back and reports the broken faces with their bbox. A mesh that trimesh calls watertight in
memory proves nothing; the file the slicer reads is what matters, so the gate is the trip.

## Looking costs about 3 s — look after every build

`snapshot` renders a 96,000-triangle mesh in 2.9 s and a STEP in 6.9 s. `gary_render(path,
views="sheet")` composites iso, front, right and top into one PNG, and takes a mesh (.stl, .3mf,
.glb) as happily as a STEP. `gary_generate` and `gary_pipeline` attach `preview_png` to
**every** result, pass or fail — the picture of a failure is the one worth having.

## Where files go
Each project is a folder in `projects/`: `scene.json` is the part, `exports/` has the files you saved, `.history/` every earlier step.

## Command line (optional)
- Run the app service: `./.venv/bin/python -m forma_cad.service` (port 4193).
- Text → CAD: `./.venv/bin/python -m nim "50mm cube with 5mm holes"`.
- Self-check the whole engine: `./.venv/bin/python -m forma_cad.selfcheck`.
- Provider keys: `./.venv/bin/python -m nim config set NVIDIA_API_KEY …` (also `FAL_KEY`, `HF_TOKEN`).

## If something looks stuck
- An error toast says what happened and what to try — read it, adjust, retry. Undo is safe.
- A drawing that won't generate is usually a high-detail mesh: simplify it (lower the import
  triangle budget) and try again.
