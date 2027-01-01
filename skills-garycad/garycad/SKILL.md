---
name: garycad
description: Design and change real CAD parts with GaryCAD's gary_* tools. Use when asked for a part, bracket, enclosure, gear, screw, adapter or fixture, for a STEP, STL, 3MF or drawing, or to change, measure or check one. Covers planning a part, building it in steps, looking, checking, and code that stays editable by hand.
---

# Making parts with GaryCAD

GaryCAD builds exact solids on this computer from build123d Python. Units are mm, Z is up. The tools say what they take; this page says how to work.

**A part is right when it measures right.** Code that ran without an error is not proof, and a picture is not a measurement.

## 1. Plan before the first call

Write down, for yourself:

- What it does, what it touches, what loads it, and how it will be made (printed, milled, bought).
- Every size that was given. For a size that was not given and matters, choose a sensible one and say so in your answer. Ask only when a wrong guess would waste the part.
- The bodies. Things that move or are made apart are separate bodies: `box`, `lid`, `pin`.
- What you expect to measure: size over all, number of solids, holes with diameters, and the volume. Work the volume out by hand; a missing hole shows up there first.

Do not model what can be bought or is standard. `gary_find` has ISO screws and nuts, the holes a screw needs, heat-set inserts, bearings, gears, snaps, materials, and 2,300 ready parts, and tells you the lines to write.

## 2. Build in steps

`gary_open` the project first. If it exists, read what is there and change that; do not start again.

Then one `gary_run` for each step, biggest shape first: body, holes and pockets, ribs and bosses, and fillets and chamfers last. Names stay from call to call, so a step sends only its new lines.

```python
# plate with rounded corners
length, width, thick, corner = 80, 50, 6, 5  # mm
part = extrude(RectangleRounded(length, width, corner), thick)
```

```python
# four M5 clearance holes
hole, edge = 5.5, 10
part -= [loc * Cylinder(hole / 2, 3 * thick) for loc in GridLocations(length - 2 * edge, width - 2 * edge, 2, 2)]
```

Send the spec with `expected` as soon as you know it: `{"size": [80, 50, 6], "holes": [{"diameter": 5.5, "count": 4}], "solids": 1}`. It is saved and checked on every later step. Include only what is true already, and add to it as the part grows.

A step that fails, breaks the spec or splits the part is refused, and the last good part stays. Read `error` and `hint`, fix the cause, send the step again. Do not loosen the spec to get past it. After two refusals in a row, look at it: `gary_look` with `compare="refused"`.

Name a good state with `snapshot` before you try something risky.

## 3. Look

Every step returns a picture. Look at it and ask what a person holding the part would ask: is the hole on the right face, does the rib touch, is it the right way up?

- `cut="x=0"` shows the inside. Use it for anything hollow, for wall thickness and for screw posts.
- `label="edges"`, `"faces"` or `"holes"` writes the ids that `gary_edit` takes.
- `zoom="e12"` for small things: threads, snaps, lips.

## 4. Check

Before you say it is done, `gary_check`. It measures against the spec and finds thin walls, overhangs, and overlaps or gaps between bodies. Then compare the volume with the one you worked out.

Fits, when nothing else is given, for printed parts: 0.2 mm on each side to slide, 0.1 mm to press. For screws use the holes `gary_find` gives.

`gary_export` last, only the formats that are needed: `step` for CAD and machining, `3mf` or `stl` to print, `drawing` for a workshop.

Tell the person the sizes and the volume you measured, what you chose for them, and what you did not check. Do not call a part strong: nothing here calculates stress.

## Code that a person can still change

The script is the part. A person can open it, change a number, and get the part back, if you write it like this:

- **Named sizes at the top**, with a word or a comment for what they are. No bare numbers in the shapes, and a size that follows from others is written that way: `length - 2 * wall`.
- **One feature per line**, one idea per step. Start a step with a comment that names it.
- **Make holes together** with `GridLocations` or `PolarLocations` in one line. It is quicker and it is one thing to change.
- **Cut deeper than needed.** `Cylinder(r, 3 * thick)` goes through whatever happens to `thick`.
- **Let shapes overlap** where they join. Shapes that only touch do not fuse.
- **Pick edges by where they are, not by number**, because numbers change: `part.edges().filter_by(Axis.Z)`, `.group_by(Axis.Z)[-1]`, `.filter_by(GeomType.CIRCLE)`, `.sort_by_distance((x, y, z))[0]`.
- **Fillets last**, larger before smaller. When one fails it is too large for its face: make it smaller, or pick fewer edges.
- `align=(Align.CENTER, Align.CENTER, Align.MIN)` puts a shape on the ground, so heights are heights.
- Turn a profile with `revolve(Plane.XZ * face, Axis.Z)`, pull one with `extrude(Plane.XZ * face, width / 2, both=True)`.
- For threads take the line from `gary_find`. A thread that will be cut with a tap, or is only for show, is a plain hole or cylinder.

When a person changed a size, the next reply says so in one line. Keep their number.

## Small edits without code

`gary_edit` takes ids from `gary_look`: fillet or chamfer edges, push or pull a face, shell, add a hole or a shape, or set one named size with `script.set {"dimension": "wall", "value": 3}`. When the change alters a size you saved in `expected`, send the new numbers in `expected` with the edit; without them it is refused. Use it when the request is one change to an existing part. `gary_history` undoes, goes back and compares; nothing is lost.
