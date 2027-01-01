// What each drawing tool makes from its clicks. The same code draws the shape that follows the pointer and the one that
// stays, so what is seen is what comes.

import { addCurve, addPoint, addRule, apart, arcFrom, between, circleThrough, cross, dot, endsOf, heading, isAxis, left, minus, nearestOn, pieces, plus, unit, wrap, type Drawing, type XY } from "./model";
import type { Snap } from "./snap";

export type DrawId = "line" | "rectangle" | "middle" | "circle" | "circle3" | "arc" | "tangent" | "ellipse" | "slot" | "polygon" | "spline" | "point";
export type Typed = Record<string, number>;
/** A size that can be typed while the shape follows the pointer. */
export type Entry = { key: string; label: string; unit: "mm" | "°"; value: number; min?: number };
export type Options = { middle: boolean; sides: number };

type Kit = {
  /** How many clicks it takes; Infinity until the person stops. */
  clicks: number;
  prompts: string[];
  /** Why it cannot start at this place, in words. */
  start?: (drawing: Drawing, spot: Snap) => string | null;
  entries: (at: XY[], options: Options) => Entry[];
  /** The last click, moved so that the typed sizes hold. */
  place: (at: XY[], typed: Typed, options: Options) => XY;
  /** Puts the shape in the drawing. Gives the curves it made. */
  make: (drawing: Drawing, spots: Snap[], typed: Typed, options: Options) => string[];
};

const DEG = 180 / Math.PI;
const degrees = (from: XY, to: XY) => { const angle = wrap(Math.atan2(to.y - from.y, to.x - from.x)) * DEG; return angle > 180 ? angle - 360 : angle; };
const polar = (from: XY, far: number, angle: number): XY => ({ x: from.x + far * Math.cos(angle / DEG), y: from.y + far * Math.sin(angle / DEG) });
const sign = (value: number) => (value < 0 ? -1 : 1);

/** The point a click stands for: the one it landed on, or a new one with what it caught on. */
export function pin(drawing: Drawing, spot: Snap, moved = false) {
  if (spot.point && drawing.points[spot.point] && !moved) return spot.point;
  const id = addPoint(drawing, spot.at);
  if (!moved) for (const rule of spot.rules) if (rule.to && !rule.line) addRule(drawing, rule.kind, [id, rule.to]);
  return id;
}

/** Length and direction, as the line and the slot take them. */
const reach = (label: string) => ({
  entries: ([a, b]: XY[]): Entry[] => [{ key: "length", label, unit: "mm", value: apart(a, b), min: 0.01 }, { key: "angle", label: "Angle", unit: "°", value: degrees(a, b) }],
  place: ([a, b]: XY[], typed: Typed): XY => polar(a, typed.length ?? apart(a, b), typed.angle ?? degrees(a, b)),
});
const run = reach("Length"), centres = reach("Between the middles");
function direction(drawing: Drawing, line: string, spot: Snap, typed: Typed) {
  if (typed.angle === undefined) { for (const rule of spot.rules) if (rule.line) addRule(drawing, rule.kind, rule.to ? [line, rule.to] : [line]); return; }
  const turn = Math.abs(wrap((typed.angle + 180) / DEG) * DEG - 180); // from 0 to 180, on whichever side it points
  if (turn < 1e-9 || Math.abs(turn - 180) < 1e-9) addRule(drawing, "level", [line]);
  else if (Math.abs(turn - 90) < 1e-9) addRule(drawing, "upright", [line]);
  else addRule(drawing, "angle", [line, "ax"], turn);
}
const typedAny = (typed: Typed) => Object.keys(typed).length > 0;

/** A curve that ends at this point and that something can run on from. */
const endsAt = (drawing: Drawing, point: string | undefined) => (point ? Object.entries(drawing.curves).find(([id, curve]) => !isAxis(id) && endsOf(curve)?.includes(point))?.[0] : undefined);

const rectangle: Kit = {
  clicks: 2,
  prompts: ["Click one corner, or drag from it", "Click the opposite corner, or type the width, Tab, and the height"],
  entries: ([a, b], { middle }) => [{ key: "width", label: "Width", unit: "mm", value: Math.abs(b.x - a.x) * (middle ? 2 : 1), min: 0.01 }, { key: "height", label: "Height", unit: "mm", value: Math.abs(b.y - a.y) * (middle ? 2 : 1), min: 0.01 }],
  place: ([a, b], typed, { middle }) => { const k = middle ? 0.5 : 1; return { x: typed.width === undefined ? b.x : a.x + sign(b.x - a.x) * typed.width * k, y: typed.height === undefined ? b.y : a.y + sign(b.y - a.y) * typed.height * k }; },
  make: (drawing, [from, to], typed, { middle }) => {
    const b = to.at, a = middle ? plus(from.at, minus(from.at, b)) : from.at;
    if (Math.abs(b.x - a.x) < 1e-6 || Math.abs(b.y - a.y) < 1e-6) return [];
    const centre = middle ? pin(drawing, from) : null;
    const first = middle ? addPoint(drawing, a) : pin(drawing, from), third = pin(drawing, to, typedAny(typed));
    const ring = [first, addPoint(drawing, { x: b.x, y: a.y }), third, addPoint(drawing, { x: a.x, y: b.y })];
    if (new Set(ring).size < 4) return [];
    const lines = ring.map((point, i) => addCurve(drawing, { kind: "line", a: point, b: ring[(i + 1) % 4] }));
    lines.forEach((line, i) => addRule(drawing, i % 2 ? "upright" : "level", [line]));
    if (centre) addRule(drawing, "middle", [centre, first, third]);
    if (typed.width !== undefined) addRule(drawing, "distance", [ring[0], ring[1]], typed.width);
    if (typed.height !== undefined) addRule(drawing, "distance", [ring[1], ring[2]], typed.height);
    return lines;
  },
};

export const KITS: Record<DrawId, Kit> = {
  line: {
    clicks: Infinity,
    prompts: ["Click where the first line starts", "Click where it ends, or type its length. Click the first point to close the outline, Enter to stop"],
    entries: (at) => run.entries(at.slice(-2)),
    place: (at, typed) => run.place(at.slice(-2), typed),
    make: (drawing, spots, typed) => {
      const [from, to] = spots.slice(-2), a = pin(drawing, from), b = pin(drawing, to, typedAny(typed));
      if (a === b) return [];
      const line = addCurve(drawing, { kind: "line", a, b });
      if (typed.length !== undefined) addRule(drawing, "distance", [a, b], typed.length);
      direction(drawing, line, to, typed);
      return [line];
    },
  },
  rectangle,
  middle: {
    ...rectangle,
    prompts: ["Click where its middle should be", "Click a corner, or type the width, Tab, and the height"],
    entries: (at, options) => rectangle.entries(at, { ...options, middle: true }),
    place: (at, typed, options) => rectangle.place(at, typed, { ...options, middle: true }),
    make: (drawing, spots, typed, options) => rectangle.make(drawing, spots, typed, { ...options, middle: true }),
  },
  circle: {
    clicks: 2,
    prompts: ["Click the middle of the circle", "Click how wide it is, or type the diameter"],
    entries: ([a, b]) => [{ key: "diameter", label: "Diameter", unit: "mm", value: 2 * apart(a, b), min: 0.01 }],
    place: ([a, b], typed) => (typed.diameter === undefined ? b : plus(a, apart(a, b) ? unit(minus(b, a)) : { x: 1, y: 0 }, typed.diameter / 2)),
    make: (drawing, [middle, rim], typed) => {
      const r = apart(middle.at, rim.at);
      if (r < 1e-3) return [];
      const circle = addCurve(drawing, { kind: "circle", c: pin(drawing, middle), r });
      if (typed.diameter !== undefined) addRule(drawing, "diameter", [circle], typed.diameter);
      else if (rim.point) addRule(drawing, "on", [rim.point, circle]);
      return [circle];
    },
  },
  arc: {
    clicks: 3,
    prompts: ["Click where the arc starts", "Click where it ends", "Click a place it runs through, or type the radius"],
    entries: (at) => {
      if (at.length < 3) return [{ key: "length", label: "Straight across", unit: "mm", value: apart(at[0], at[1]), min: 0.01 }];
      const found = circleThrough(at[0], at[2], at[1]);
      return [{ key: "radius", label: "Radius", unit: "mm", value: found ? found.r : apart(at[0], at[1]) / 2, min: apart(at[0], at[1]) / 2 }];
    },
    place: (at, typed) => {
      if (at.length < 3) return typed.length === undefined ? at[1] : plus(at[0], unit(minus(at[1], at[0])), typed.length);
      if (typed.radius === undefined) return at[2];
      const [a, b, m] = at, half = apart(a, b) / 2, r = Math.max(half, typed.radius), side = sign(cross(minus(b, a), minus(m, a))), foot = between(a, b), out = left(unit(minus(b, a)));
      const deep = Math.abs(dot(minus(m, foot), out)) > r ? r + Math.sqrt(r * r - half * half) : r - Math.sqrt(r * r - half * half);
      return plus(foot, out, side * deep);
    },
    make: (drawing, [from, to, over], typed) => {
      const a = pin(drawing, from), b = pin(drawing, to, false);
      if (a === b) return [];
      const [p, q] = [drawing.points[a], drawing.points[b]], found = over && circleThrough(p, over.at, q);
      if (!found) return [addCurve(drawing, { kind: "line", a, b, helper: !over })];
      const centre = addPoint(drawing, found.c), around = cross(minus(q, p), minus(over.at, p)) < 0; // through a place on the right of a to b goes anticlockwise
      const arc = addCurve(drawing, around ? { kind: "arc", a, b, c: centre } : { kind: "arc", a: b, b: a, c: centre });
      if (typed.radius !== undefined) addRule(drawing, "radius", [arc], typed.radius);
      if (typed.length !== undefined) addRule(drawing, "distance", [a, b], typed.length);
      for (const rule of over.rules) if (rule.line && rule.to) addRule(drawing, rule.kind, [arc, rule.to]);
      return [arc];
    },
  },
  circle3: {
    clicks: 3,
    prompts: ["Click the first place the circle runs through", "Click the second place", "Click the third place"],
    entries: () => [],
    place: (at) => at[at.length - 1],
    make: (drawing, [one, two, three]) => {
      if (!three) return [addCurve(drawing, { kind: "line", a: pin(drawing, one), b: pin(drawing, two), helper: true })];
      const found = circleThrough(one.at, two.at, three.at);
      if (!found) return [];
      const circle = addCurve(drawing, { kind: "circle", c: addPoint(drawing, found.c), r: found.r });
      for (const { point } of [one, two, three]) if (point) addRule(drawing, "on", [point, circle]);
      return [circle];
    },
  },
  tangent: {
    clicks: 2,
    prompts: ["Click the end of a line or an arc for it to run on from", "Click where the arc ends"],
    start: (drawing, { point }) => (endsAt(drawing, point) ? null : "Start at the end of a line or an arc, so that it can run on from there"),
    entries: () => [],
    place: (at) => at[at.length - 1],
    make: (drawing, [from, to]) => {
      const before = endsAt(drawing, from.point), a = pin(drawing, from), b = pin(drawing, to);
      if (!before || a === b) return [];
      const piece = arcFrom(drawing.points[a], arrival(drawing, before, a), drawing.points[b]);
      const made = addCurve(drawing, piece.kind === "line" ? { kind: "line", a, b } : piece.sweep > 0 ? { kind: "arc", a, b, c: addPoint(drawing, piece.c) } : { kind: "arc", a: b, b: a, c: addPoint(drawing, piece.c) });
      if (piece.kind === "arc" && drawing.curves[before].kind !== "spline") addRule(drawing, "touching", [before, made]);
      return [made];
    },
  },
  ellipse: {
    clicks: 3,
    prompts: ["Click the middle of the ellipse", "Click the end of one axis, or type its length", "Click how wide it is the other way, or type it"],
    entries: (at) => (at.length < 3 ? [{ key: "length", label: "Length", unit: "mm", value: 2 * apart(at[0], at[1]), min: 0.01 }] : [{ key: "width", label: "Width", unit: "mm", value: 2 * besideLine(at), min: 0.01 }]),
    place: (at, typed) => {
      if (at.length < 3) return typed.length === undefined ? at[1] : plus(at[0], apart(at[0], at[1]) ? unit(minus(at[1], at[0])) : { x: 1, y: 0 }, typed.length / 2);
      if (typed.width === undefined) return at[2];
      const out = left(unit(minus(at[1], at[0])));
      return plus(at[0], out, (typed.width / 2) * sign(dot(minus(at[2], at[0]), out)));
    },
    make: (drawing, [middle, end, wide], typed) => {
      const c = pin(drawing, middle), b = pin(drawing, end, typed.length !== undefined);
      if (b === c) return [];
      if (!wide) return [addCurve(drawing, { kind: "line", a: c, b, helper: true })];
      const [m, q] = [drawing.points[c], drawing.points[b]], r = besideLine([m, q, wide.at]);
      if (r < 1e-3) return [];
      const a = addPoint(drawing, plus(m, minus(q, m), -1)), made = addCurve(drawing, { kind: "ellipse", a, b, c, r });
      if (Math.abs(q.y - m.y) < 1e-6) addRule(drawing, "level", [a, b]); else if (Math.abs(q.x - m.x) < 1e-6) addRule(drawing, "upright", [a, b]);
      if (typed.length !== undefined) addRule(drawing, "distance", [a, b], typed.length);
      if (typed.width !== undefined) addRule(drawing, "diameter", [made], typed.width);
      return [made];
    },
  },
  point: {
    clicks: 1,
    prompts: ["Click where the point should be. It is there to measure from and to draw by"],
    entries: () => [],
    place: (at) => at[at.length - 1],
    make: (drawing, [spot]) => {
      if (spot.point) return [];
      const id = pin(drawing, spot);
      drawing.points[id].own = true;
      return [id];
    },
  },
  slot: {
    clicks: 3,
    prompts: ["Click the middle of one round end", "Click the middle of the other end, or type how far apart they are", "Click how wide the slot is, or type its width"],
    entries: (at) => (at.length < 3 ? centres.entries(at) : [{ key: "width", label: "Width", unit: "mm", value: 2 * besideLine(at), min: 0.01 }]),
    place: (at, typed) => {
      if (at.length < 3) return centres.place(at, typed);
      if (typed.width === undefined) return at[2];
      const out = left(unit(minus(at[1], at[0])));
      return plus(at[0], out, (typed.width / 2) * sign(dot(minus(at[2], at[0]), out)));
    },
    make: (drawing, spots, typed) => {
      const [one, two, wide] = spots, a = pin(drawing, one), b = pin(drawing, two, typed.length !== undefined || typed.angle !== undefined);
      if (a === b) return [];
      if (!wide) return [addCurve(drawing, { kind: "line", a, b, helper: true })];
      const [p, q] = [drawing.points[a], drawing.points[b]], r = besideLine([p, q, wide.at]), out = left(unit(minus(q, p)));
      if (r < 1e-3) return [];
      const [p1, q1, q2, p2] = [plus(p, out, -r), plus(q, out, -r), plus(q, out, r), plus(p, out, r)].map((at) => addPoint(drawing, at));
      const lower = addCurve(drawing, { kind: "line", a: p1, b: q1 }), end = addCurve(drawing, { kind: "arc", a: q1, b: q2, c: b }), upper = addCurve(drawing, { kind: "line", a: q2, b: p2 }), start = addCurve(drawing, { kind: "arc", a: p2, b: p1, c: a });
      for (const pair of [[lower, end], [end, upper], [upper, start], [start, lower]]) addRule(drawing, "touching", pair);
      addRule(drawing, "equal", [end, start]);
      const spine = addCurve(drawing, { kind: "line", a, b, helper: true }); // to centre it by
      direction(drawing, spine, two, typed);
      if (typed.length !== undefined) addRule(drawing, "distance", [a, b], typed.length);
      if (typed.width !== undefined) addRule(drawing, "diameter", [end], typed.width);
      return [lower, end, upper, start, spine];
    },
  },
  polygon: {
    clicks: 2,
    prompts: ["Click the middle", "Click how wide it is, or type the width from flat to flat"],
    entries: ([a, b]) => [{ key: "width", label: "Flat to flat", unit: "mm", value: 2 * apart(a, b), min: 0.01 }],
    place: ([a, b], typed) => (typed.width === undefined ? b : plus(a, apart(a, b) ? unit(minus(b, a)) : { x: 0, y: -1 }, typed.width / 2)),
    make: (drawing, [middle, flat], typed, { sides }) => {
      const r = apart(middle.at, flat.at), first = Math.atan2(flat.at.y - middle.at.y, flat.at.x - middle.at.x) - Math.PI / sides, corner = r / Math.cos(Math.PI / sides);
      if (r < 1e-3) return [];
      const c = pin(drawing, middle), ring = Array.from({ length: sides }, (_, i) => addPoint(drawing, polar(middle.at, corner, (first + (2 * Math.PI * i) / sides) * DEG)));
      // The corners lie on one circle and a side touches the other. The inner one carries the size.
      const inner = addCurve(drawing, { kind: "circle", c, r, helper: true }), outer = addCurve(drawing, { kind: "circle", c, r: corner, helper: true }), lines = ring.map((a, i) => addCurve(drawing, { kind: "line", a, b: ring[(i + 1) % sides] }));
      ring.forEach((point) => addRule(drawing, "on", [point, outer]));
      lines.slice(1).forEach((line) => addRule(drawing, "equal", [lines[0], line]));
      addRule(drawing, "touching", [lines[0], inner]);
      const way = minus(flat.at, middle.at);
      if (Math.abs(way.x) < 1e-6) addRule(drawing, "level", [lines[0]]); else if (Math.abs(way.y) < 1e-6) addRule(drawing, "upright", [lines[0]]);
      if (typed.width !== undefined) addRule(drawing, "diameter", [inner], typed.width);
      return [...lines, inner, outer];
    },
  },
  spline: {
    clicks: Infinity,
    prompts: ["Click the first place the curve runs through", "Click the next place. Enter stops, and a click on the first point closes it"],
    entries: () => [],
    place: (at) => at[at.length - 1],
    make: (drawing, spots) => {
      const through = spots.map((spot) => pin(drawing, spot)).filter((id, i, all) => i === 0 || id !== all[i - 1]);
      return through.length < 2 ? [] : [addCurve(drawing, { kind: "spline", through })];
    },
  },
};

const besideLine = ([a, b, at]: XY[]) => Math.abs(cross(unit(minus(b, a)), minus(at, a)));

/** The direction in which a curve arrives at one of its ends. */
export function arrival(drawing: Drawing, id: string, point: string): XY {
  const all = pieces(drawing, drawing.curves[id]), at = drawing.points[point], last = all[all.length - 1];
  if (nearestOn(last, at) > 0.5) return heading(last, 1);
  const way = heading(all[0], 0);
  return { x: -way.x, y: -way.y };
}
