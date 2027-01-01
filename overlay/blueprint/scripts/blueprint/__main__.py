"""Draws a part from its STEP file: views, sizes and notes on a sheet, as DXF and, when asked, PDF and SVG.

    python -m blueprint model.step -o drawing.dxf --pdf --views front,top,right,iso --sheet A3 --section z=10
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import date

from build123d import GeomType
from forma_cad.errors import OpError

from . import features, kept, layout, section
from .annotations import apply_annotations, load_annotations
from .plan import Drafting, block
from .projection import STANDARD_VIEWS, corners, edge_points, load_step
from .sheet import LINE, SIZES, Sheet, width_of

TITLES = {"iso": "ISOMETRIC VIEW", "section": "SECTION A-A"}


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="blueprint", description="Draw a STEP file as an engineering drawing")
    parser.add_argument("input", nargs="?", help="the STEP file (leave it out with --sheet-only)")
    parser.add_argument("-o", "--output", required=True, help="the DXF to write")
    parser.add_argument("--pdf", action="store_true", help="write a PDF beside it")
    parser.add_argument("--svg", action="store_true", help="write an SVG beside it")
    parser.add_argument("--views", default="front,top,right,iso", help=f"some of {','.join(STANDARD_VIEWS)}")
    parser.add_argument("--section", help="also cut the part through, such as z=10")
    parser.add_argument("--sheet", default="A3", choices=list(SIZES))
    parser.add_argument("--title", help="the name of the part (default: the file's)")
    parser.add_argument("--dwg-number")
    parser.add_argument("--revision", default="A")
    parser.add_argument("--by", default="3D3D GaryCAD", help="who drew it")
    parser.add_argument("--page", default="", help="which sheet of a set this is, such as 2/5")
    parser.add_argument("--note", action="append", default=[], help="a line of one's own at the bottom left; may be given again")
    parser.add_argument("--material", default="ASA")
    parser.add_argument("--scale-text", help="what stands under SCALE")
    parser.add_argument("--job", default="")
    parser.add_argument("--tolerance", default="±0.5 (noted ±0.1)")
    parser.add_argument("--annotations", help="a JSON file with sizes, notes, tables and lines of one's own")
    parser.add_argument("--marks", help="a JSON file with the notes that stand on the part: [{text?, points, out}]")
    parser.add_argument("--keep", help="a folder of this shape's own, where its views are kept for the next sheet")
    parser.add_argument("--no-hole-dims", action="store_true", help="no notes on holes, pins, rounds and bevels")
    parser.add_argument("--no-auto-dims", action="store_true", help="no sizes along the views, for a sheet whose annotations have them")
    parser.add_argument("--sheet-only", action="store_true", help="draw the annotations alone, without a part")
    args = parser.parse_args(arguments)
    if args.sheet_only and not args.annotations:
        parser.error("--sheet-only needs --annotations")
    if not args.sheet_only and not args.input:
        parser.error("a STEP file is needed (or --sheet-only)")
    if not args.sheet_only and not os.path.exists(args.input):
        parser.error(f"{args.input} not found")
    names = [] if args.sheet_only else [name.strip() for name in args.views.split(",") if name.strip()]
    unknown = [name for name in names if name not in STANDARD_VIEWS]
    if unknown:
        parser.error(f"Unknown drawing view {unknown[0]!r}; use {', '.join(STANDARD_VIEWS)}")
    try:
        draw(args, names)
    except (ValueError, OpError) as error:
        parser.error(str(error))


def draw(args, names: list[str]) -> Sheet:
    annotations = load_annotations(args.annotations) if args.annotations else None
    source = os.path.splitext(os.path.basename(args.input or args.annotations))[0]
    model, views, part, cut_faces, cut_at = None, {}, None, [], None
    if not args.sheet_only:
        model = load_step(args.input)
        solids = model.solids()
        part = features.read(solids[0].wrapped) if len(solids) == 1 else None
        views = {name: kept.view(args.keep, model, name) for name in names}
        if args.section:
            cut_at = section.parse(args.section)
            views["section"], cut_faces = kept.cut(args.keep, model, *cut_at)
    sheet = Sheet(args.sheet)
    drafting, placements = _plan(args, sheet, model, part, views, cut_at)
    scale = placements[0].scale if placements else 1.0
    for place in placements:
        if place.name != "iso":
            scale = place.scale
    sheet.frame(title=args.title or source.replace("_", " ").replace("-", " ").title(), number=args.dwg_number or f"DWG-3D3D-{source.upper()}",
                material=args.material, date=date.today().isoformat(), by=args.by, tolerance=args.tolerance, revision=args.revision, job=args.job, page=args.page,
                scale=args.scale_text or ("AS NOTED" if args.sheet_only else layout.ratio(scale)))
    for place in placements:
        view = views[place.name]
        for layer, edges in (("HIDDEN", [] if place.name in ("iso", "section") else view.hidden), ("TANGENT", view.smooth), ("OUTLINE", view.visible)):
            draw_edges(sheet.space, edges, place, view, layer)
        if place.name == "section":
            _hatch(sheet, cut_faces, place, view)
        place.block.draw(sheet, place.center_x, place.center_y)
    sheet.general_notes(drafting.general)
    if annotations:
        apply_annotations(sheet.space, annotations, placements=placements, views=views)

    stem = os.path.splitext(args.output)[0]
    for path, wanted in ((args.output, True), (f"{stem}.pdf", args.pdf), (f"{stem}.svg", args.svg)):
        if wanted:
            sheet.save(path)
            print(f"{os.path.splitext(path)[1][1:].upper()} saved: {path}")
    return sheet


def _plan(args, sheet: Sheet, model, part, views: dict, cut_at):
    """What stands where. A part with too much on it for the sheet gets the size of the whole and a word about the rest."""
    low, high = corners(model) if model else (None, None)
    marks = []
    if model and args.marks:
        with open(args.marks, encoding="utf-8") as f:
            marks = json.load(f)
    for full in (True, False):
        drafting = Drafting(part if full else None, views, sizes=not args.no_auto_dims, notes=not args.no_hole_dims)
        if model and not (part and full):
            if not args.no_auto_dims:
                drafting.whole_only(tuple(high - low))
            if part:
                drafting.general.append("TOO MUCH FOR ONE SHEET. ALL OTHER SIZES ARE EXACT IN THE STEP FILE.")
            elif not args.note:
                drafting.general.append(f"{len(model.solids())} PARTS. THE SIZES OF EACH BELONG ON A SHEET OF ITS OWN.")
        drafting.general += args.note
        if marks:
            drafting.marked(marks, tuple((low + high) / 2))
        if cut_at:
            drafting.cut("xyz".index(cut_at[0]), cut_at[1], tuple((low + high) / 2))

        def room(name: str, scale: float, main_scale: float):
            title = TITLES.get(name, f"{name.upper()} VIEW") + ("" if scale == main_scale else f" ({layout.ratio(scale)})")
            return block(views[name], drafting.wanted[name], scale, title)
        drafting.general = sheet.wrapped(drafting.general)
        notes = (max(map(width_of, drafting.general)), len(drafting.general) * LINE) if drafting.general else (0.0, 0.0)
        try:
            return drafting, layout.arrange(views, room, sheet.width, sheet.height, notes)
        except ValueError:
            if not (part and full):
                raise


def draw_edges(space, edges, place, view, layer: str) -> None:
    """Lines, circles and arcs as what they are, so that a machine can follow them; other curves as short lines."""
    x0, y0, x1, y1 = view.bbox_2d
    scale, look = place.scale, {"layer": layer}

    def to_sheet(x, y):
        return place.center_x + (x - (x0 + x1) / 2) * scale, place.center_y + (y - (y0 + y1) / 2) * scale
    for edge in edges:
        if edge.geom_type == GeomType.CIRCLE:
            centre, radius = to_sheet(*tuple(edge.arc_center)[:2]), edge.radius * scale
            if edge.is_closed:
                space.add_circle(centre, radius, dxfattribs=look)
                continue
            first, middle, last = (math.degrees(math.atan2(y - centre[1], x - centre[0]))
                                   for x, y in (to_sheet(*tuple(edge.position_at(t))[:2]) for t in (0, 0.5, 1)))
            if (middle - first) % 360 > (last - first) % 360:
                first, last = last, first
            space.add_arc(centre, radius, first, last, dxfattribs=look)
            continue
        points = [to_sheet(x, y) for x, y in edge_points(edge)]
        if len(points) == 2:
            space.add_line(*points, dxfattribs=look)
        else:
            space.add_lwpolyline(points, dxfattribs=look).dxf.flags |= 128       # dashes run on around the curve


def _hatch(sheet: Sheet, faces, place, view) -> None:
    x0, y0, x1, y1 = view.bbox_2d
    for rings in faces:
        hatch = sheet.space.add_hatch(dxfattribs={"layer": "HATCH", "hatch_style": 0})
        hatch.set_pattern_fill("ANSI31", scale=1.0)
        for i, ring in enumerate(rings):
            hatch.paths.add_polyline_path([(place.center_x + (x - (x0 + x1) / 2) * place.scale, place.center_y + (y - (y0 + y1) / 2) * place.scale)
                                           for x, y in ring], is_closed=True, flags=1 if i == 0 else 16)


if __name__ == "__main__":
    sys.exit(main())
