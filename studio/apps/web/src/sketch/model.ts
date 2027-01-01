// A drawing on a flat sheet: points, the curves between them, and the rules and sizes that hold them. No screen here.
// Lengths are millimetres in the sheet's own two directions.

export type XY = { x: number; y: number };
/** `fixed` is for what belongs to the part and not to the drawing: its edges, the middle and the two axes. */
export type Point = XY & { fixed?: boolean; /** Put there by hand, so it stays although no curve uses it. */ own?: boolean };
type Common = { fixed?: boolean; /** Only there to draw by; never part of the outline. */ helper?: boolean };
export type Line = Common & { kind: "line"; a: string; b: string };
/** From a to b, anticlockwise about c. */
export type Arc = Common & { kind: "arc"; a: string; b: string; c: string };
export type Circle = Common & { kind: "circle"; c: string; r: number };
/** A smooth curve through its points. */
export type Spline = Common & { kind: "spline"; through: string[] };
/** a and b are the ends of one axis, c is the middle between them, and r is half of the other axis. */
export type Ellipse = Common & { kind: "ellipse"; a: string; b: string; c: string; r: number };
/** A straight step to a place, or an arc through one place to the next. The first only says where it begins. */
export type Run = Array<["L", number, number] | ["A", number, number, number, number]>;
/** What was drawn in another program. It keeps its form: a and b are the middles of its left and right side, and its paths are in
 *  parts of that width, about the middle between the two. */
export type Traced = Common & { kind: "traced"; a: string; b: string; paths: Run[] };
export type Curve = Line | Arc | Circle | Spline | Ellipse | Traced;

export type Relation = "level" | "upright" | "parallel" | "square" | "equal" | "touching" | "on" | "middle" | "mirrored";
type SizeKind = "distance" | "across" | "up" | "gap" | "radius" | "diameter" | "angle";
/** `same` is the id of the size this one takes its value from: the sides of an outline that was drawn at a distance. */
export type Rule = { kind: Relation | SizeKind; on: string[]; value?: number; same?: string };
export type Drawing = { points: Record<string, Point>; curves: Record<string, Curve>; rules: Record<string, Rule>; next: number };

export const SIZES: ReadonlySet<string> = new Set<SizeKind>(["distance", "across", "up", "gap", "radius", "diameter", "angle"]);
export const isSize = (rule: Rule) => SIZES.has(rule.kind);

/** The middle of the sheet and its two axes are in every drawing. */
export const ORIGIN = "o", AXIS_X = "ax", AXIS_Y = "ay";
export function blank(): Drawing {
  return {
    points: { o: { x: 0, y: 0, fixed: true }, ox: { x: 100, y: 0, fixed: true }, oy: { x: 0, y: 100, fixed: true } },
    curves: { ax: { kind: "line", a: "o", b: "ox", fixed: true, helper: true }, ay: { kind: "line", a: "o", b: "oy", fixed: true, helper: true } },
    rules: {}, next: 1,
  };
}
const HIDDEN = new Set(["ox", "oy"]);
export const shown = (id: string) => !HIDDEN.has(id);
export const isAxis = (id: string) => id === AXIS_X || id === AXIS_Y;

export const copy = (drawing: Drawing): Drawing => structuredClone(drawing);
export const newId = (drawing: Drawing, kind: "p" | "c" | "r") => `${kind}${drawing.next++}`;
export function addPoint(drawing: Drawing, { x, y }: XY) { const id = newId(drawing, "p"); drawing.points[id] = { x, y }; return id; }
export function addCurve(drawing: Drawing, curve: Curve) { const id = newId(drawing, "c"); drawing.curves[id] = curve; return id; }
export function addRule(drawing: Drawing, kind: Rule["kind"], on: string[], value?: number) {
  const id = newId(drawing, "r");
  drawing.rules[id] = value === undefined ? { kind, on } : { kind, on, value };
  return id;
}

export const minus = (a: XY, b: XY): XY => ({ x: a.x - b.x, y: a.y - b.y });
export const plus = (a: XY, b: XY, k = 1): XY => ({ x: a.x + b.x * k, y: a.y + b.y * k });
export const dot = (a: XY, b: XY) => a.x * b.x + a.y * b.y;
export const cross = (a: XY, b: XY) => a.x * b.y - a.y * b.x;
export const long = (a: XY) => Math.hypot(a.x, a.y);
export const apart = (a: XY, b: XY) => Math.hypot(a.x - b.x, a.y - b.y);
export const unit = (a: XY): XY => { const l = long(a) || 1; return { x: a.x / l, y: a.y / l }; };
export const left = (a: XY): XY => ({ x: -a.y, y: a.x });
export const between = (a: XY, b: XY, t = 0.5): XY => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
export const bearing = (from: XY, to: XY) => Math.atan2(to.y - from.y, to.x - from.x);
export const TURN = 2 * Math.PI;
/** An angle from 0 up to a full turn. */
export const wrap = (angle: number) => ((angle % TURN) + TURN) % TURN;

export const pointsOf = (curve: Curve): string[] => curve.kind === "line" || curve.kind === "traced" ? [curve.a, curve.b] : curve.kind === "arc" || curve.kind === "ellipse" ? [curve.a, curve.b, curve.c] : curve.kind === "circle" ? [curve.c] : curve.through;
/** The two ends of an open curve. */
export const endsOf = (curve: Curve): [string, string] | null => curve.kind === "circle" || curve.kind === "ellipse" || curve.kind === "traced" ? null : curve.kind === "spline" ? [curve.through[0], curve.through[curve.through.length - 1]] : [curve.a, curve.b];

/** A curve as plain numbers: straight pieces and arcs, which is all the outline and the pointer need. */
export type Piece = { kind: "line"; a: XY; b: XY } | { kind: "arc"; c: XY; r: number; from: number; sweep: number }; // sweep is + for anticlockwise
export const along = (piece: Piece, t: number): XY => piece.kind === "line" ? between(piece.a, piece.b, t) : { x: piece.c.x + piece.r * Math.cos(piece.from + piece.sweep * t), y: piece.c.y + piece.r * Math.sin(piece.from + piece.sweep * t) };
export const heading = (piece: Piece, t: number): XY => {
  if (piece.kind === "line") return unit(minus(piece.b, piece.a));
  const angle = piece.from + piece.sweep * t, way = Math.sign(piece.sweep);
  return { x: -Math.sin(angle) * way, y: Math.cos(angle) * way };
};
export const lengthOf = (piece: Piece) => piece.kind === "line" ? apart(piece.a, piece.b) : piece.r * Math.abs(piece.sweep);
/** How far along a piece the place nearest to a point is, from 0 to 1. */
export function nearestOn(piece: Piece, at: XY): number {
  if (piece.kind === "line") { const d = minus(piece.b, piece.a); return Math.min(1, Math.max(0, dot(minus(at, piece.a), d) / (dot(d, d) || 1))); }
  const angle = bearing(piece.c, at), t = wrap(piece.sweep > 0 ? angle - piece.from : piece.from - angle) / Math.abs(piece.sweep);
  if (t <= 1) return t;
  return apart(at, along(piece, 0)) < apart(at, along(piece, 1)) ? 0 : 1;
}

export function pieces(drawing: Drawing, curve: Curve): Piece[] {
  const at = (id: string) => drawing.points[id];
  if (curve.kind === "line") return [{ kind: "line", a: at(curve.a), b: at(curve.b) }];
  if (curve.kind === "circle") return [{ kind: "arc", c: at(curve.c), r: curve.r, from: 0, sweep: TURN }];
  if (curve.kind === "spline") return smooth(curve.through.map(at));
  if (curve.kind === "ellipse") return oval(at(curve.a), at(curve.b), curve.r);
  if (curve.kind === "traced") return runs(drawing, curve).flat();
  const from = bearing(at(curve.c), at(curve.a));
  return [{ kind: "arc", c: at(curve.c), r: radiusOf(drawing, curve), from, sweep: wrap(bearing(at(curve.c), at(curve.b)) - from) || TURN }];
}
/** The pieces of a curve that hang together. Only what came from a file has more than one run of them. */
export function runs(drawing: Drawing, curve: Curve): Piece[][] {
  if (curve.kind !== "traced") return [pieces(drawing, curve)];
  const { [curve.a]: a, [curve.b]: b } = drawing.points, c = between(a, b), u = minus(b, a), v = left(u), at = (x: number, y: number) => ({ x: c.x + u.x * x + v.x * y, y: c.y + u.y * x + v.y * y });
  return curve.paths.map((path) => {
    let from = at(path[0][1], path[0][2]);
    return path.slice(1).map((step): Piece => {
      const start = from, round = step[0] === "A" ? at(step[1], step[2]) : null;
      from = step[0] === "A" ? at(step[3], step[4]) : at(step[1], step[2]);
      const found = round && circleThrough(start, round, from);
      if (!round || !found) return { kind: "line", a: start, b: from };
      const first = bearing(found.c, start), turn = wrap(bearing(found.c, from) - first);
      return { kind: "arc", c: found.c, r: found.r, from: first, sweep: cross(minus(round, start), minus(from, start)) > 0 ? turn : turn - TURN };
    });
  });
}
export const radiusOf = (drawing: Drawing, curve: Curve): number => curve.kind === "circle" || curve.kind === "ellipse" ? curve.r : curve.kind === "arc" ? (apart(drawing.points[curve.c], drawing.points[curve.a]) + apart(drawing.points[curve.c], drawing.points[curve.b])) / 2 : 0;
export const middleOf = (drawing: Drawing, curve: Curve): XY => { if (curve.kind === "traced") return between(drawing.points[curve.a], drawing.points[curve.b]); const all = pieces(drawing, curve); return along(all[Math.floor((all.length - 1) / 2)], curve.kind === "spline" && all.length % 2 === 0 ? 1 : 0.5); };

/** The circle through three points, or null when they lie on one line. */
export function circleThrough(a: XY, b: XY, c: XY): { c: XY; r: number } | null {
  const p = minus(b, a), q = minus(c, a), d = 2 * cross(p, q);
  if (Math.abs(d) < 1e-9 * (long(p) * long(q) + 1e-12) || !d) return null;
  const pp = dot(p, p), qq = dot(q, q), o = { x: (q.y * pp - p.y * qq) / d, y: (p.x * qq - q.x * pp) / d };
  return { c: plus(a, o), r: long(o) };
}
/** The arc that starts at a in a given direction and ends at b. */
export function arcFrom(a: XY, way: XY, b: XY): Piece {
  const chord = minus(b, a), side = cross(way, chord), straight = long(chord);
  if (Math.abs(side) < 1e-7 * straight && dot(way, chord) > 0) return { kind: "line", a, b };
  const r = (straight * straight) / (2 * (Math.abs(side) || 1e-9)), turn = side >= 0 ? 1 : -1, c = plus(a, left(way), r * turn), from = bearing(c, a), to = bearing(c, b);
  return { kind: "arc", c, r, from, sweep: turn > 0 ? wrap(to - from) : -wrap(from - to) };
}

const FIT = 0.01; // mm between a smooth curve and the arcs that stand for it

/** The part of a curve between two values of t, as arcs that run into each other without a corner. */
export function fitted(place: (t: number) => XY, way: (t: number) => XY, from: number, to: number, depth = 0): Piece[] {
  const pair = biarc(place(from), way(from), place(to), way(to));
  const off = pair && [0.2, 0.4, 0.6, 0.8].some((t) => { const spot = place(from + (to - from) * t); return Math.min(...pair.map((piece) => apart(spot, along(piece, nearestOn(piece, spot))))) > FIT; });
  if ((off || !pair) && depth < 8) return [...fitted(place, way, from, (from + to) / 2, depth + 1), ...fitted(place, way, (from + to) / 2, to, depth + 1)];
  return pair ?? [{ kind: "line", a: place(from), b: place(to) }];
}

/** An ellipse from the ends of one axis and half of the other. */
export function oval(a: XY, b: XY, r: number): Piece[] {
  const c = between(a, b), u = minus(b, c), v = { x: left(unit(u)).x * r, y: left(unit(u)).y * r };
  const place = (t: number) => plus(plus(c, u, Math.cos(t)), v, Math.sin(t)), way = (t: number) => unit(plus({ x: -u.x * Math.sin(t), y: -u.y * Math.sin(t) }, v, Math.cos(t)));
  return [0, 1, 2, 3].flatMap((quarter) => fitted(place, way, (quarter * Math.PI) / 2, ((quarter + 1) * Math.PI) / 2));
}

/** A smooth curve through points, as arcs that run into each other without a corner. */
export function smooth(at: XY[]): Piece[] {
  if (at.length < 2) return [];
  if (at.length === 2) return [{ kind: "line", a: at[0], b: at[1] }];
  const closed = apart(at[0], at[at.length - 1]) < 1e-9, last = at.length - 1;
  const steps = at.slice(1).map((point, i) => Math.sqrt(apart(point, at[i])) || 1e-6); // centripetal, so it never loops between points
  const slope = (i: number): XY => {
    const before = i > 0 ? i - 1 : closed ? last - 1 : -1, after = i < last ? i + 1 : closed ? 1 : -1;
    if (before < 0 || after < 0) return { x: NaN, y: NaN };
    const h0 = steps[i > 0 ? i - 1 : last - 1], h1 = steps[i < last ? i : 0];
    const d0 = minus(at[i], at[before]), d1 = minus(at[after], at[i]);
    return { x: (d0.x / h0 * h1 + d1.x / h1 * h0) / (h0 + h1), y: (d0.y / h0 * h1 + d1.y / h1 * h0) / (h0 + h1) };
  };
  const slopes = at.map((_, i) => slope(i));
  const free = (end: number, next: number, h: number) => { const d = minus(at[next], at[end]), k = end < next ? 1 : -1; slopes[end] = { x: (3 * d.x * k / h - slopes[next].x) / 2, y: (3 * d.y * k / h - slopes[next].y) / 2 }; };
  if (!closed) { free(0, 1, steps[0]); free(last, last - 1, steps[last - 1]); }
  const out: Piece[] = [];
  for (let i = 0; i < last; i += 1) {
    const h = steps[i], [a, b, p, q] = [at[i], at[i + 1], slopes[i], slopes[i + 1]];
    const place = (t: number): XY => { const s = 1 - t, [w0, w1, w2, w3] = [(1 + 2 * t) * s * s, t * s * s * h, t * t * (3 - 2 * t), -t * t * s * h]; return { x: w0 * a.x + w1 * p.x + w2 * b.x + w3 * q.x, y: w0 * a.y + w1 * p.y + w2 * b.y + w3 * q.y }; };
    const way = (t: number): XY => { const e = 1e-5, lo = Math.max(0, t - e), hi = Math.min(1, t + e); return unit(minus(place(hi), place(lo))); };
    out.push(...fitted(place, way, 0, 1));
  }
  return out;
}
/** Two arcs that leave a in one direction, arrive at b in another, and meet without a corner. */
function biarc(a: XY, wa: XY, b: XY, wb: XY): Piece[] | null {
  const v = minus(b, a), t = plus(wa, wb), vt = dot(v, t), vv = dot(v, v), k = 2 * (1 - dot(wa, wb));
  const d = k < 1e-9 ? (Math.abs(dot(v, wb)) < 1e-12 ? NaN : vv / (4 * dot(v, wb))) : (-vt + Math.sqrt(vt * vt + k * vv)) / k;
  if (!(d > 0) || !Number.isFinite(d)) return null;
  const m = between(plus(a, wa, d), plus(b, wb, -d)), first = arcFrom(a, wa, m), back = arcFrom(b, { x: -wb.x, y: -wb.y }, m);
  const second: Piece = back.kind === "line" ? { kind: "line", a: m, b } : { ...back, from: back.from + back.sweep, sweep: -back.sweep };
  return [first, second];
}

// ---- sizes ----

/** What a size measures now. Angles are in degrees. */
export function measure(drawing: Drawing, rule: Rule): number {
  const { points, curves } = drawing, [a, b] = rule.on;
  switch (rule.kind) {
    case "distance": return apart(points[a], points[b]);
    case "across": return Math.abs(points[b].x - points[a].x);
    case "up": return Math.abs(points[b].y - points[a].y);
    case "radius": return radiusOf(drawing, curves[a]);
    case "diameter": return 2 * radiusOf(drawing, curves[a]);
    case "gap": return curves[a] && curves[a].kind !== "line" ? Math.abs(radiusOf(drawing, curves[a]) - radiusOf(drawing, curves[b])) : Math.abs(offLine(drawing, a, curves[b] as Line));
    case "angle": { const p = wayOf(drawing, curves[a] as Line), q = wayOf(drawing, curves[b] as Line); return (Math.abs(Math.atan2(cross(p, q), dot(p, q))) * 180) / Math.PI; }
    default: return 0;
  }
}
export const wayOf = (drawing: Drawing, line: Line): XY => minus(drawing.points[line.b], drawing.points[line.a]);
/** How far a point, or the first end of a line, is to the left of another line. */
export function offLine(drawing: Drawing, what: string | XY, line: Line) {
  const point = typeof what !== "string" ? what : drawing.points[what] ?? drawing.points[(drawing.curves[what] as Line).a], a = drawing.points[line.a];
  return cross(unit(wayOf(drawing, line)), minus(point, a));
}

/** Take away points no curve uses, and rules about things that are gone. A corner that was rounded stays while a size is measured from it. */
export function sweep(drawing: Drawing) {
  const { points, curves, rules } = drawing, there = (id: string) => Boolean(points[id] ?? curves[id]);
  for (const [id, rule] of Object.entries(rules)) if (!rule.on.every(there)) delete rules[id];
  const used = new Set([...Object.values(curves).flatMap(pointsOf), ...Object.values(rules).flatMap((rule) => (isSize(rule) ? rule.on : []))]);
  for (const [id, point] of Object.entries(points)) if (!used.has(id) && !point.fixed && !point.own) delete points[id];
  for (const [id, rule] of Object.entries(rules)) if (!rule.on.every(there) || (rule.same && !rules[rule.same])) { if (rule.on.every(there)) delete rule.same; else delete rules[id]; }
  return drawing;
}

/** The drawing without the edges of the part it does not lean on: what is kept in the project. */
export function lean(drawing: Drawing): Drawing {
  const out = copy(drawing), named = new Set([...Object.values(out.rules).flatMap((rule) => rule.on), ...Object.values(out.curves).filter((curve) => !curve.fixed).flatMap(pointsOf)]);
  for (const [id, curve] of Object.entries(out.curves)) if (curve.fixed && !isAxis(id) && !named.has(id)) delete out.curves[id];
  const kept = new Set([...named, ...Object.values(out.curves).flatMap(pointsOf)]);
  for (const [id, point] of Object.entries(out.points)) if (point.fixed && id !== ORIGIN && !kept.has(id)) delete out.points[id];
  const tidy = (value: number) => Math.round(value * 1e7) / 1e7;
  for (const point of Object.values(out.points)) { point.x = tidy(point.x); point.y = tidy(point.y); }
  for (const curve of Object.values(out.curves)) if (curve.kind === "circle" || curve.kind === "ellipse") curve.r = tidy(curve.r);
  return out;
}
