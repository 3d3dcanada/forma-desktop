# GaryCAD

GaryCAD lets an AI agent design real CAD parts on your own computer: you ask in plain words, and you get a STEP file that has been measured against what you asked for.

It works inside the agent app you already use: Claude Code, Claude Desktop, Codex, Cursor, VS Code, Windsurf, Goose or Gemini CLI. It needs no account and no key of its own. GaryCAD sends nothing anywhere, unless you give it a model key yourself and ask it to write a part from words.
The parts are exact solids, not meshes, so they open in any CAD program and can be machined as well as printed. GaryCAD is free software under the AGPL-3.0.

## Start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python and everything else. In this folder, run:

```bash
uvx --from . garycad setup
```

It lists the agent apps on your computer, asks which ones should have GaryCAD, and shows what it writes. The first run downloads the CAD kernel, so give it a few minutes.
Restart the app, and GaryCAD is there.

If something does not work, this builds a small part and says what is missing:

```bash
uvx --from . garycad doctor
```

On a Linux server without a desktop the CAD kernel needs one system library first: `apt install libgl1`.

## From a request to a STEP file

> Make a clip that holds a 25 mm pipe against a wall, with two M5 screws. I want to 3D print it.

The agent plans the sizes, then builds in small steps. After each step it gets the measurements and a picture back. This is the whole part, in four steps:

```python
# feet, flat on the wall
pipe, gap, wall, width = 25, 0.4, 4, 20  # mm
foot, thick, corner = 16, 5, 4
bore = (pipe + gap) / 2
outer = bore + wall
part = extrude(RectangleRounded(2 * (outer + foot), width, corner), thick)
```
```python
# arch over the pipe
part += extrude(Plane.XZ * Pos(0, bore) * Circle(outer), width / 2, both=True)
part += extrude(Rectangle(2 * outer, width), bore)
part = split(part, bisect_by=Plane.XY, keep=Keep.TOP)
```
```python
# room for the pipe, open to the wall
part -= extrude(Plane.XZ * Pos(0, bore) * Circle(bore), width, both=True)
part -= extrude(Rectangle(2 * bore, 2 * width), bore)
```
```python
# two clearance holes for M5
hole = 5.5
part -= [loc * Cylinder(hole / 2, 3 * thick) for loc in GridLocations(2 * outer + foot, 0, 2, 1)]
```

![The pipe clip from four sides, with its sizes](../media/pipe-clip.webp)

With the last step the agent sent what it expected: one solid, 65.4 x 20 x 29.4 mm, two 5.5 mm holes, and the volume it had worked out by hand, 8,620.3 mm³. GaryCAD measured the part and answered `met (4 of 4)`.
Had a hole been missing, the answer would have named it. From then on, a step that breaks one of these numbers is refused and the last good part stays.

Then it checked the part for printing. The thinnest wall is 4 mm. The arch would need support as it stands, so the advice is to print the clip on its side.

The part is in `exports/part.step`, with a 3MF for the printer and a dimensioned drawing as PDF and DXF if you ask for them. `setup` tells you the folder. The code above is saved too, and it runs without GaryCAD.
To change the part, ask again: "make it for a 32 mm pipe". Or change the number yourself in the studio below.

## How well it works

Twelve parts built through GaryCAD, three times each. Every volume was worked out by hand first, without CAD.

| Part | GaryCAD | build123d alone | build123d-mcp | Volume, mm³ | Off from the hand calculation | One closed solid for each body |
|---|---|---|---|---|---|---|
| Flange | 1.58 s | 0.09 s | 4.50 s | 92,474.9 | 0.000 % | yes |
| Enclosure with lid | 4.12 s | 0.27 s | 4.53 s | 27,801.8; 10,963.1 | 0.000 % | yes |
| L bracket, gusset, countersinks | 2.95 s | 0.10 s | 4.21 s | 30,101.7 | 0.000 % | yes |
| 20-tooth gear | 3.01 s | 0.18 s | 5.27 s | 11,778.2 | 0.051 % | yes |
| M8 x 30 bolt | 10.32 s | 2.86 s | 39.42 s | 2,048.7 | 0.002 % | yes |
| M8 nut | 3.77 s | 0.85 s | 8.35 s | 696.1 | 0.000 % | yes |
| Snap-fit box | 1.82 s | 0.15 s | 4.55 s | 11,418.9; 5,204.5 | 0.000 % | yes |
| Hinge | 2.13 s | 0.17 s | 4.30 s | 4,324.8; 3,749.3; 885.9 | 0.000 % | yes |
| Knob with M4 insert hole | 2.13 s | 0.11 s | 3.90 s | 15,478.8 | 0.000 % | yes |
| Phone stand | 2.66 s | 0.13 s | 4.24 s | 81,671.7 | 0.000 % | yes |
| Hose adapter, 19 to 13 mm | 1.48 s | 0.04 s | 4.22 s | 7,484.0 | 0.000 % | yes |
| Plate with 30 holes | 1.99 s | 0.12 s | 4.89 s | 61,136.9 | 0.000 % | yes |

The times are for the same code: through GaryCAD, in build123d alone, which is the library under it, and through [build123d-mcp](https://github.com/pzfreo/build123d-mcp), a good and smaller tool for the same job.
GaryCAD is slower than build123d alone, because after every step it builds the part again from its saved code, measures it and draws it from four sides. build123d-mcp is much quicker than GaryCAD when you do not want the picture.
How this was measured, and what went wrong first, is in [benchmarks/RESULTS.md](../benchmarks/RESULTS.md).

## What it does not do

- **It does not know whether a part is strong enough.** There is no stress calculation. Judge that yourself, or have it judged, before anything depends on the part.
- **It does not write the code.** Your agent does, and a better model makes better parts. The table is about the tools, with code written by hand.
- **It is not a sandbox.** The agent's code runs on your computer, with limits on time, memory, network and writing that stop accidents, not attacks. [What the limits are](../forma_mcp/README.md#code-from-an-agent-is-code).
- It makes no circuit boards, no sheet metal parts that unfold, and no lifelike pictures.
- It has been tested on Linux. macOS and Windows should work and have not been tried.

## The desktop app

The studio shows the same project the agent works on. Drag faces, round edges, change any named size, undo what the agent did. It hears of your changes, and keeps the numbers you set by hand.

![The pipe clip in the studio, with its named sizes on the left](../media/studio.webp)

To run it from this folder on Linux you also need [Node.js](https://nodejs.org) 18 or later. Once:

```bash
uv venv --seed -p 3.12 .venv
```
```bash
uv pip install -p .venv/bin/python -r requirements-lock-linux.txt
```

Then, each time, with the folder that `setup` said your parts go to:

```bash
GARY_DATA_DIR="$HOME/.local/share/ca.3d3d.forma" ./dev.sh
```

It says which address to open. The projects your agent made are on the first page.

## For people who build on it

| Folder | |
|---|---|
| [`forma_mcp`](../forma_mcp/README.md) | The tools an agent uses, the installer, and how they work |
| `forma_cad`, `nim`, `overlay` | The document, the geometry service, making a part from words with your own model key, drawings and printers |
| `studio`, `desktop` | The app |
| `domains` | Screws, threads, gears and snaps, material data, and 2,300 ready parts |
| `skills-garycad` | How an agent should work with GaryCAD; `setup` installs it |
| `skills`, `packages` | Code by others that GaryCAD is built on, unchanged ([VENDOR.md](../VENDOR.md)) |

GaryCAD stands on [build123d](https://github.com/gumyr/build123d) and OpenCascade, and began as a fork of [text-to-cad](https://github.com/earthtojake/text-to-cad). Everything taken from others is listed in [THIRD-PARTY.md](../THIRD-PARTY.md).
