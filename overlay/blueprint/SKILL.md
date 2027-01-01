---
name: blueprint
description: Generate engineering drawings (DXF, PDF, SVG) from STEP files, with views, sections, every size and hole note, and a title block, in the ASME manner. Use when the user needs engineering drawings, blueprints, or 2D technical documentation from 3D CAD models.
---

# Blueprint Engine

## Use this skill when

The user asks for engineering drawings, blueprints, DXF output from a STEP model, dimensioned views, section views, technical documentation, or ASME-compliant drawings.

## CLI

```bash
.venv/bin/python -m overlay.blueprint.scripts.blueprint model.step -o drawing.dxf --pdf
.venv/bin/python -m overlay.blueprint.scripts.blueprint model.step -o drawing.dxf --views front,top,right,iso
.venv/bin/python -m overlay.blueprint.scripts.blueprint model.step -o section.dxf --section "z=10"
.venv/bin/python -m overlay.blueprint.scripts.blueprint model.step -o drawing.dxf --sheet A3 --material ASA
```

Leave out what the program writes by itself with `--no-auto-dims` (sizes along the views) and
`--no-hole-dims` (notes on holes, pins, rounds and bevels). `--annotations notes.json` adds your own sizes,
notes, tables and lines; `--sheet-only` draws those alone, before there is a part.

## What is on the sheet

1. The views asked for, in third angle, at the largest standard scale that fits. Hidden edges are dashed, and
   where a round runs into a flat face the edge is thin. An isometric view has no hidden lines and no sizes.
2. Every size read from the exact shape, once, in the view that shows it best: length, width and height, the place
   of every step, wall, hole and slot, and the diameter and length of every pin. Where places lie close together,
   all are given from one edge.
3. Notes on holes (`4X Ø5.4 THRU`, `CBORE Ø9.5 X 3 DEEP`, countersinks, depths, `FAR SIDE`), slots, pins, rounds
   and bevels. Equal ones share one note.
4. With `--section x=42`: the cut faces hatched, and the cutting line with its letters in the view where it is a line.
5. A title block.

What the shape cannot say belongs in an annotation file: threads, fits, finishes, welds.

If a part has more sizes than the sheet has room for, only the size of the whole stands on it, and a note says so:
take a larger sheet. A file with several parts gets the size of the whole; draw each part on a sheet of its own.

## Layers

| Layer | What is on it |
|---|---|
| OUTLINE | Visible edges, thick |
| TANGENT | Edges between a round and a flat face, thin |
| HIDDEN | Hidden edges, dashed |
| CENTER | Centre marks and axes |
| DIMENSION | Sizes and notes |
| SECTION | The cutting line |
| HATCH | Cut faces |
| TITLEBLOCK | Border and title block |
| TEXT | Names of the views, general notes |

Straight edges are lines, round ones are circles and arcs, and sizes are real dimensions, so other programs can
measure and change them.

## Sheets

A4 (297x210), A3 (420x297), A2 (594x420), A1 (841x594), A0 (1189x841). Default: A3. One unit in the DXF, SVG and PDF
is one millimetre of paper: print at actual size, with the printer's fit to page off. Long titles shrink, then are
cut short, to stay in their cell.

A view, section or sheet that cannot be drawn is refused before a file is written.
