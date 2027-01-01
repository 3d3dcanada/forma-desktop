// A shape put on the sheet by numbers alone: its sizes, and how far its middle is from two edges. This is how a phone draws.

import { KITS, type Entry, type Options, type Typed } from "./draw";
import { ORIGIN, addPoint, addRule, along, apart, copy, isAxis, left, pieces, plus, type Drawing, type XY } from "./model";
import type { Snap } from "./snap";
import { solve } from "./solve";

export type Shape = "rectangle" | "circle" | "slot" | "polygon" | "line";
/** `x` and `y` are where its middle lies, or where a line starts, counted from `cornerOf`. */
export type Laid = { kind: Shape; sizes: Typed; sides: number; x: number; y: number };
type Ask = Omit<Entry, "value">;
const LENGTH: Ask = { key: "length", label: "Length", unit: "mm", min: 0.01 }, WIDTH: Ask = { key: "width", label: "Width", unit: "mm", min: 0.01 }, ANGLE: Ask = { key: "angle", label: "Angle", unit: "°" };
export const ASKS: Record<Shape, Ask[]> = {
  rectangle: [WIDTH, { ...LENGTH, key: "height" }],
  circle: [{ ...WIDTH, key: "diameter", label: "Diameter" }],
  slot: [{ ...LENGTH, label: "Between the round ends" }, WIDTH, ANGLE],
  polygon: [{ ...WIDTH, label: "Flat to flat" }],
  line: [LENGTH, ANGLE],
};
const FIRST: Record<Shape, Typed> = { rectangle: { width: 20, height: 10 }, circle: { diameter: 5 }, slot: { length: 15, width: 5, angle: 0 }, polygon: { width: 10 }, line: { length: 20, angle: 0 } };

/** The left and the lower edge of the face, each with a point on it. On the workplane both are its middle. */
export function cornerOf(drawing: Drawing) {
  const edges = Object.entries(drawing.curves).filter(([id, curve]) => curve.fixed && !isAxis(id)), places = edges.flatMap(([, curve]) => pieces(drawing, curve).flatMap((piece) => Array.from({ length: 33 }, (_, i) => along(piece, i / 32))));
  if (!places.length) return { x: 0, y: 0, face: false, left: ORIGIN, low: ORIGIN };
  const x = Math.min(...places.map((at) => at.x)), y = Math.min(...places.map((at) => at.y)), ends = Object.entries(drawing.points).filter(([id, point]) => point.fixed && id !== "ox" && id !== "oy");
  const on = (way: "x" | "y", low: number) => ends.find(([, point]) => Math.abs(point[way] - low) < 1e-6)?.[0] ?? ORIGIN; // a round face has no corner to measure from
  return { x, y, face: true, left: on("x", x), low: on("y", y) };
}

/** A shape to begin with: in the middle of the face, or of the workplane. */
export function begun(drawing: Drawing, kind: Shape): Laid {
  const corner = cornerOf(drawing), tidy = (value: number) => Math.round(value * 100) / 100 || 0;
  return { kind, sizes: FIRST[kind], sides: 6, x: tidy(-corner.x), y: tidy(-corner.y) };
}

/** The same shape again, beside the one before. */
export const beside = (laid: Laid): Laid => ({ ...laid, x: Math.round((laid.x + (laid.sizes.diameter ?? 0) + (laid.sizes.width ?? 0) + (laid.kind === "slot" || laid.kind === "line" ? laid.sizes.length : 0) + 5) * 100) / 100 });

/** The drawing with the shape in it, or null when it cannot be. */
export function withShape(drawing: Drawing, { kind, sizes, sides, x, y }: Laid): Drawing | null {
  const next = copy(drawing), corner = cornerOf(drawing), middle: XY = { x: corner.x + x, y: corner.y + y }, options: Options = { middle: true, sides }, kit = KITS[kind];
  const spot = (at: XY): Snap => ({ at, rules: [], guides: [] }), turn = ((sizes.angle ?? 0) * Math.PI) / 180, way = { x: Math.cos(turn), y: Math.sin(turn) };
  const from = kind === "slot" ? plus(middle, way, -sizes.length / 2) : middle, at = [from];
  if (kind === "slot") at.push(plus(from, way, sizes.length));
  at.push(kit.place([...at, kind === "slot" ? plus(from, left(way)) : plus(from, kind === "polygon" ? { x: 0, y: -1 } : kind === "line" ? way : { x: 1, y: 1 })], sizes, options));
  const made = kit.make(next, at.map(spot), sizes, options);
  if (!made.length) return null;
  const curve = next.curves[made.at(-1) as string], first = next.curves[made[0]];
  // What the two distances go to.
  let held: string;
  if (kind === "slot" && curve.kind === "line") { held = addPoint(next, middle); addRule(next, "middle", [held, curve.a, curve.b]); }
  else if (first.kind === "circle") held = first.c;
  else if (curve.kind === "circle") held = curve.c;
  else if (kind === "line" && first.kind === "line") held = first.a;
  else held = Object.keys(next.points).find((id) => !drawing.points[id] && apart(next.points[id], middle) < 1e-9) as string;
  addRule(next, "across", [corner.left, held], Math.abs(middle.x - next.points[corner.left].x));
  addRule(next, "up", [corner.low, held], Math.abs(middle.y - next.points[corner.low].y));
  return solve(next) ? next : null;
}
