// Where a click really lands: on a point, a middle, a curve, in line with something, or on the grid. It also says
// which rules follow from that, so that what looks connected is connected.

import { ORIGIN, along, apart, between, cross, dot, isAxis, left, minus, nearestOn, offLine, pieces, plus, pointsOf, shown, unit, type Drawing, type Relation, type XY } from "./model";
import { meetings } from "./outline";

/** `rules` are about the new point, or about the new line when `line` is set. `guides` are drawn as thin lines. */
export type Snap = { at: XY; point?: string; rules: Array<{ kind: Relation; to?: string; line?: boolean }>; guides: Array<[XY, XY]>; word?: string };
export type SnapFrom = {
  start?: XY; // the line being drawn starts here
  startId?: string;
  last?: string; // the curve that ends there
  way?: XY; // the direction in which it arrives
  skip?: Set<string>; // points and curves that are moving themselves
};

/** `reach` is how far the pointer may be off, in mm, and `grid` the step to round to, or 0. */
export function snap(drawing: Drawing, at: XY, reach: number, grid: number, from: SnapFrom = {}): Snap {
  const { points, curves } = drawing, skip = from.skip ?? new Set<string>(), used = new Set([...Object.entries(curves).filter(([id]) => !skip.has(id)).flatMap(([, curve]) => pointsOf(curve)), ...Object.entries(points).flatMap(([id, point]) => (point.own ? [id] : []))]);
  let near: { id: string; far: number } | null = null;
  for (const [id, point] of Object.entries(points)) {
    if (skip.has(id) || !shown(id) || !used.has(id)) continue;
    const far = apart(point, at);
    if (far < reach * 1.3 && (!near || far < near.far)) near = { id, far };
  }
  if (near) return { at: { ...points[near.id] }, point: near.id, rules: [], guides: [], word: near.id === ORIGIN ? "Middle of the sheet" : "Point" };

  let on: { id: string; at: XY; far: number } | null = null;
  for (const [id, curve] of Object.entries(curves)) {
    if (skip.has(id) || curve.kind === "spline" || curve.kind === "ellipse" || curve.kind === "traced") continue;
    if (curve.kind === "line" && !isAxis(id)) { const middle = between(points[curve.a], points[curve.b]); if (apart(middle, at) < reach) return { at: middle, rules: [{ kind: "middle", to: id }], guides: [], word: "Middle" }; }
    const [piece] = pieces(drawing, curve);
    const spot = isAxis(id) ? (id === "ax" ? { x: at.x, y: 0 } : { x: 0, y: at.y }) : along(piece, nearestOn(piece, at)), far = apart(spot, at) + (isAxis(id) ? reach * 0.3 : 0);
    if (far < reach && (!on || far < on.far)) on = { id, at: spot, far };
  }

  // Lines the point could be in line with: level and upright from the start and from other points, square to the last line, on from the last arc.
  type Guide = { at: XY; way: XY; far: number; rule?: Snap["rules"][number]; word: string };
  const guides: Guide[] = [], add = (base: XY, way: XY, word: string, rule?: Guide["rule"]) => {
    const far = Math.abs(cross(unit(way), minus(at, base)));
    if (far < reach) guides.push({ at: base, way: unit(way), far: rule ? far * 0.5 : far, rule, word });
  };
  const { start, way, last } = from;
  if (start && apart(start, at) > reach) {
    add(start, { x: 1, y: 0 }, "Level", { kind: "level", line: true });
    add(start, { x: 0, y: 1 }, "Upright", { kind: "upright", line: true });
    if (way && last && !guides.length) {
      if (curves[last]?.kind === "line") add(start, left(way), "Square", { kind: "square", to: last, line: true });
      else if (dot(way, minus(at, start)) > 0) add(start, way, "Touching", { kind: "touching", to: last, line: true });
    }
  }
  for (const id of used) if (shown(id) && !skip.has(id) && id !== from.startId && id !== ORIGIN) { add(points[id], { x: 1, y: 0 }, "In line"); add(points[id], { x: 0, y: 1 }, "In line"); }
  guides.sort((a, b) => a.far - b.far);
  const first = guides[0], line = (guide: Guide, end: XY): [XY, XY] => [guide.at, end];

  if (on) {
    // A line drawn along another keeps its direction, also when its length is typed and it ends somewhere else.
    const { id } = on, base = curves[id], follows = start && base.kind === "line" && Math.abs(offLine(drawing, start, base)) < 1e-6;
    const caught: Snap["rules"] = [{ kind: "on", to: id }, ...(follows ? [isAxis(id) ? { kind: id === "ax" ? "level" as const : "upright" as const, line: true } : { kind: "parallel" as const, to: id, line: true }] : [])];
    const word = drawing.curves[id].fixed && !isAxis(id) ? "Edge" : isAxis(id) ? "Axis" : "On the line";
    // Where the curve crosses a guide, when that is just as close.
    for (const guide of guides) {
      const [piece] = pieces(drawing, curves[id]), far = 1e4, run = { kind: "line" as const, a: plus(guide.at, guide.way, -far), b: plus(guide.at, guide.way, far) };
      const hits = isAxis(id) ? meetings(run, { kind: "line", a: id === "ax" ? { x: -far, y: 0 } : { x: 0, y: -far }, b: id === "ax" ? { x: far, y: 0 } : { x: 0, y: far } }) : meetings(run, piece);
      const hit = hits.filter((spot) => apart(spot, at) < reach * 1.5).sort((a, b) => apart(a, at) - apart(b, at))[0];
      if (hit && Math.abs(dot(guide.way, curveWay(drawing, id))) < 0.999) return { at: hit, rules: [{ kind: "on", to: id }, ...(guide.rule ? [guide.rule] : [])], guides: [line(guide, hit)], word };
    }
    const curve = curves[id];
    if (curve.kind === "line" && grid) { const way = curveWay(drawing, id), base = points[curve.a], t = Math.round(dot(minus(at, base), way) / grid) * grid, spot = plus(base, way, t); if (apart(spot, at) < Math.max(reach, grid)) return { at: spot, rules: caught, guides: [], word }; }
    return { at: on.at, rules: caught, guides: [], word };
  }
  if (first) {
    const other = guides.find((guide) => Math.abs(cross(guide.way, first.way)) > 0.2);
    if (other) {
      const t = cross(minus(other.at, first.at), other.way) / cross(first.way, other.way), spot = plus(first.at, first.way, t);
      if (apart(spot, at) < reach * 2) return { at: spot, rules: [first, other].flatMap((guide) => (guide.rule ? [guide.rule] : [])), guides: [line(first, spot), line(other, spot)], word: first.word };
    }
    const t = dot(minus(at, first.at), first.way), step = grid ? Math.round(t / grid) * grid : t, spot = plus(first.at, first.way, first.rule ? step : t);
    const rounded = first.rule || !grid ? spot : { x: first.way.x ? Math.round(spot.x / grid) * grid : spot.x, y: first.way.y ? Math.round(spot.y / grid) * grid : spot.y };
    return { at: rounded, rules: first.rule ? [first.rule] : [], guides: [line(first, rounded)], word: first.word };
  }
  if (grid) return { at: { x: Math.round(at.x / grid) * grid, y: Math.round(at.y / grid) * grid }, rules: [], guides: [] };
  return { at: { ...at }, rules: [], guides: [] };
}

function curveWay(drawing: Drawing, id: string): XY {
  const curve = drawing.curves[id];
  return curve.kind === "line" ? unit(minus(drawing.points[curve.b], drawing.points[curve.a])) : { x: 0, y: 0 };
}

export type Found = { id: string; far: number };
/** The point or curve under the pointer. A point wins from the curve it is on. */
export function under(drawing: Drawing, at: XY, reach: number, want: "any" | "curve" | "point" = "any"): string | null {
  let best: Found | null = null;
  if (want !== "curve") for (const [id, point] of Object.entries(drawing.points)) { const far = apart(point, at) * 0.7; if (shown(id) && far < reach && (!best || far < best.far)) best = { id, far }; }
  if (best || want === "point") return best?.id ?? null;
  for (const [id, curve] of Object.entries(drawing.curves)) {
    const far = isAxis(id) ? Math.abs(id === "ax" ? at.y : at.x) + reach * 0.4 : Math.min(...pieces(drawing, curve).map((piece) => apart(along(piece, nearestOn(piece, at)), at))) + (curve.fixed ? reach * 0.2 : 0);
    if (far < reach && (!best || far < best.far)) best = { id, far };
  }
  return best?.id ?? null;
}

