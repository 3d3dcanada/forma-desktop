"""GaryCAD Blueprint Engine — annotation sidecars.

The drafter gives the sizes it can read from the shape. What a shape does not say, such as a fit, a
finish, a thread or how parts go together, comes from here: named dimensions with explicit text,
leaders, notes, tables, and hand-placed 2D geometry, all driven from a JSON sidecar so the sheet
stays data, not code.

Two kinds of block:

  detail  — a standalone drawn region (a scheme, a scaled-up section, a profile). Its entity
            coordinates are MODEL millimetres about the block's own origin; `at` puts that origin on
            the sheet and `scale` blows it up. Needs no STEP file at all, which is what makes
            --sheet-only possible: a blueprint can exist before its solid does.

  view    — annotations layered onto an already-projected view. Entity coordinates are the view's
            PROJECTED 2D frame (front: +X right, +Z up · top: +X right, +Y up · right: +Y right,
            +Z up), mapped to the sheet as the view's own edges are, so a callout can never drift off
            its feature.

Dimension text is always written explicitly and computed from the MODEL coordinates, never measured
off the sheet — so a 4:1 detail says 7.90, not 31.60, with no dimlfac games.
"""

import json
import math

from ezdxf.enums import TextEntityAlignment

# Layers the sidecar is allowed to draw on (sheet._LAYERS).
_LAYERS = {"OUTLINE", "HIDDEN", "CENTER", "DIMENSION", "HATCH", "TITLEBLOCK", "TEXT"}

DEFAULT_TEXT_H = 2.5


def load_annotations(path):
    with open(path) as f:
        return json.load(f)


# --- coordinate mappers -----------------------------------------------------

def _detail_mapper(at, scale):
    ox, oy = at

    def to_sheet(p):
        return (ox + p[0] * scale, oy + p[1] * scale)

    return to_sheet, scale


def _view_mapper(placement, view):
    """Projected coords are relative to the view's own bbox centre, and the sheet places that centre
    at (center_x, center_y)."""
    bbox = view.bbox_2d
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    scale = placement.scale

    def to_sheet(p):
        return (placement.center_x + (p[0] - cx) * scale,
                placement.center_y + (p[1] - cy) * scale)

    return to_sheet, scale


# --- primitives -------------------------------------------------------------

def _layer(ent, default="OUTLINE"):
    lay = ent.get("layer", default)
    return lay if lay in _LAYERS else default


def _hatched(msp, points, pattern="ANSI31", scale=1.0):
    hatch = msp.add_hatch(dxfattribs={"layer": "HATCH"})
    hatch.set_pattern_fill(pattern, scale=scale)
    hatch.paths.add_polyline_path(points, is_closed=True)


def _text(msp, x, y, text, height=DEFAULT_TEXT_H, layer="TEXT",
          align=TextEntityAlignment.BOTTOM_LEFT):
    msp.add_text(text, dxfattribs={"height": height, "layer": layer}).set_placement(
        (x, y), align=align)


def _dim_linear(msp, p1, p2, offset, text, layer="DIMENSION", location=None, horiz_text=False):
    """Linear dimension between two SHEET points, carrying explicit text.

    `offset` is the perpendicular standoff in sheet mm, signed: positive puts the dimension line on
    the left-hand side of p1->p2. `location` pulls the text off the dimension line (with a leader) —
    used for diameters, whose text would otherwise sit on the centre mark it is measuring across.
    """
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return None
    nx, ny = -dy / length, dx / length
    base = ((p1[0] + p2[0]) / 2 + nx * offset, (p1[1] + p2[1]) / 2 + ny * offset)
    kwargs = {}
    override = {}
    if location is not None:
        kwargs["location"] = location
        override["dimtmove"] = 2  # text anywhere, leader drawn to it
    if horiz_text:
        # Diameter callouts radiate at every angle; text that rotates with the dimension line ends
        # up sideways and upside down around the bottom of the circle. Keep it horizontal.
        override["dimtoh"] = 1
        override["dimtih"] = 1
    dim = msp.add_linear_dim(
        base=base, p1=p1, p2=p2,
        angle=math.degrees(math.atan2(dy, dx)),
        dimstyle="3D3D", text=text,
        override=override or None,
        dxfattribs={"layer": layer},
        **kwargs,
    )
    dim.render()
    return dim


def _leader(msp, tip, text, dx=10.0, dy=8.0, height=DEFAULT_TEXT_H):
    """Arrowed leader from a feature to a note. tip is a SHEET point; dx/dy are sheet mm."""
    knee = (tip[0] + dx, tip[1] + dy)
    tail_len = max(4.0, len(text) * height * 0.32)
    tail_dir = 1.0 if dx >= 0 else -1.0
    tail = (knee[0] + tail_dir * tail_len, knee[1])
    msp.add_lwpolyline([tip, knee, tail], dxfattribs={"layer": "DIMENSION"})
    # solid arrowhead at the feature
    ang = math.atan2(knee[1] - tip[1], knee[0] - tip[0])
    a = 0.30
    h = 2.0
    head = [tip,
            (tip[0] + h * math.cos(ang - a), tip[1] + h * math.sin(ang - a)),
            (tip[0] + h * math.cos(ang + a), tip[1] + h * math.sin(ang + a))]
    hatch = msp.add_hatch(dxfattribs={"layer": "DIMENSION"})
    hatch.paths.add_polyline_path(head, is_closed=True)
    align = (TextEntityAlignment.BOTTOM_LEFT if tail_dir > 0
             else TextEntityAlignment.BOTTOM_RIGHT)
    _text(msp, knee[0] + tail_dir * 1.0, knee[1] + 0.8, text, height, align=align)


def _draw_entity(msp, ent, to_sheet, scale):
    kind = ent.get("e", "")
    layer = _layer(ent)

    if kind == "line":
        msp.add_line(to_sheet(ent["p1"]), to_sheet(ent["p2"]), dxfattribs={"layer": layer})

    elif kind == "poly":
        pts = [to_sheet(p) for p in ent["pts"]]
        msp.add_lwpolyline(pts, close=bool(ent.get("close")), dxfattribs={"layer": layer})

    elif kind == "rect":
        x, y = ent["at"]
        w, h = ent["w"], ent["h"]
        pts = [to_sheet((x, y)), to_sheet((x + w, y)),
               to_sheet((x + w, y + h)), to_sheet((x, y + h))]
        msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})

    elif kind == "circle":
        msp.add_circle(to_sheet(ent["c"]), ent["r"] * scale, dxfattribs={"layer": layer})

    elif kind == "arc":
        msp.add_arc(to_sheet(ent["c"]), ent["r"] * scale,
                    ent["start"], ent["end"], dxfattribs={"layer": layer})

    elif kind == "center":
        cx, cy = to_sheet(ent["c"])
        s = ent.get("size", 4.0)
        msp.add_line((cx - s, cy), (cx + s, cy), dxfattribs={"layer": "CENTER"})
        msp.add_line((cx, cy - s), (cx, cy + s), dxfattribs={"layer": "CENTER"})

    elif kind == "hatch":
        _hatched(msp, [to_sheet(p) for p in ent["pts"]],
                      pattern=ent.get("pattern", "ANSI31"),
                      scale=ent.get("pattern_scale", 1.0))

    elif kind == "text":
        x, y = to_sheet(ent["at"])
        _text(msp, x, y, ent["text"], ent.get("h", DEFAULT_TEXT_H), _layer(ent, "TEXT"))

    elif kind == "dim":
        p1, p2 = ent["p1"], ent["p2"]
        # The number on the sheet is the MODEL distance, always.
        text = ent.get("text") or f"{math.dist(p1, p2):.2f}"
        _dim_linear(msp, to_sheet(p1), to_sheet(p2), ent.get("offset", 8.0), text)

    elif kind == "diam":
        cx, cy = to_sheet(ent["c"])
        r = ent["r"] * scale
        text = ent.get("text") or f"Ø{ent['r'] * 2:.2f}"
        ang = math.radians(ent.get("angle", 45.0))
        p1 = (cx - r * math.cos(ang), cy - r * math.sin(ang))
        p2 = (cx + r * math.cos(ang), cy + r * math.sin(ang))
        # Text sits clear of the circle, on a leader — not across the centre mark.
        beyond = ent.get("beyond", 7.0)
        loc = (cx + (r + beyond) * math.cos(ang), cy + (r + beyond) * math.sin(ang))
        _dim_linear(msp, p1, p2, ent.get("offset", 0.0), text, location=loc, horiz_text=True)

    elif kind == "leader":
        _leader(msp, to_sheet(ent["at"]), ent["text"],
                ent.get("dx", 10.0), ent.get("dy", 8.0),
                ent.get("h", DEFAULT_TEXT_H))

    else:
        raise ValueError(f"unknown annotation entity: {kind!r}")


# --- blocks -----------------------------------------------------------------

def _draw_detail(msp, block):
    to_sheet, scale = _detail_mapper(block["at"], block.get("scale", 1.0))
    for ent in block.get("entities", []):
        _draw_entity(msp, ent, to_sheet, scale)
    if block.get("label"):
        lx, ly = block.get("label_at", (0, 0))
        _text(msp, block["at"][0] + lx, block["at"][1] + ly, block["label"],
              block.get("label_h", 3.5), "TEXT")


def _draw_view_block(msp, block, placements, views):
    name = block["view"]
    placement = next((p for p in placements if p.name == name), None)
    view = views.get(name)
    if placement is None or view is None:
        return
    to_sheet, scale = _view_mapper(placement, view)
    for ent in block.get("entities", []):
        _draw_entity(msp, ent, to_sheet, scale)


def _draw_table(msp, block):
    """A bordered grid of text. Rows are lists of cell strings; row 0 is the header."""
    x, y = block["at"]
    widths = block.get("col_widths") or [40.0] * len(block["rows"][0])
    rh = block.get("row_h", 5.0)
    th = block.get("h", 2.2)
    rows = block["rows"]
    total_w = sum(widths)
    total_h = rh * len(rows)
    top = y

    if block.get("title"):
        _text(msp, x, top + 2.0, block["title"], block.get("title_h", 3.0), "TEXT")

    msp.add_lwpolyline(
        [(x, top - total_h), (x + total_w, top - total_h),
         (x + total_w, top), (x, top)],
        close=True, dxfattribs={"layer": "TITLEBLOCK"})

    for i in range(1, len(rows)):
        yy = top - rh * i
        msp.add_line((x, yy), (x + total_w, yy),
                     dxfattribs={"layer": "TITLEBLOCK", "lineweight": 13})
    cx = x
    for w in widths[:-1]:
        cx += w
        msp.add_line((cx, top - total_h), (cx, top),
                     dxfattribs={"layer": "TITLEBLOCK", "lineweight": 13})

    for r, row in enumerate(rows):
        cx = x
        for c, cell in enumerate(row):
            _text(msp, cx + 1.2, top - rh * (r + 1) + 1.5, str(cell), th, "TEXT")
            cx += widths[c] if c < len(widths) else widths[-1]


def _draw_notes(msp, block):
    x, y = block["at"]
    lh = block.get("line_h", 4.0)
    th = block.get("h", 2.2)
    if block.get("title"):
        _text(msp, x, y, block["title"], block.get("title_h", 3.0), "TEXT")
        y -= lh * 1.4
    for line in block.get("lines", []):
        _text(msp, x, y, line, th, "TEXT")
        y -= lh


def apply_annotations(msp, spec, placements=None, views=None):
    """Render every block in a loaded annotation spec onto the sheet."""
    placements = placements or []
    views = views or {}
    for block in spec.get("blocks", []):
        kind = block.get("type", "detail")
        if kind == "detail":
            _draw_detail(msp, block)
        elif kind == "view":
            _draw_view_block(msp, block, placements, views)
        elif kind == "table":
            _draw_table(msp, block)
        elif kind == "notes":
            _draw_notes(msp, block)
        else:
            raise ValueError(f"unknown annotation block type: {kind!r}")
