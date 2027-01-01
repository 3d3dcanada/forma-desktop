// What a drawing looks like: which line gets which colour, the small signs of the rules, and where the sizes go.

import * as THREE from "three";
import { along, bearing, between, cross, dot, isAxis, isSize, left, measure, middleOf, minus, pieces, plus, pointsOf, radiusOf, runs, shown, unit, wayOf, type Drawing, type Line, type Piece, type Rule, type Traced, type XY } from "@/sketch/model";
import { steps, type Outline } from "@/sketch/outline";
import type { Snap } from "@/sketch/snap";
import { isSet, type Freedom } from "@/sketch/solve";
import { formatLength, parseLength, parseNumber } from "@/ui/units";
import type { Dim } from "@/view/Dims";
import type { SheetPicture, SheetScene, Sign, Tone } from "@/view/Sheet";

type Shown = {
  frame: THREE.Matrix4;
  drawing: Drawing;
  shape: Drawing; // with the shape that is being drawn in it
  fresh: string[];
  free: Freedom;
  outline: Outline;
  picked: string[];
  over: string | null;
  snap: Snap | null;
  raised: boolean;
  drawingOn: boolean; // in the middle of a shape
  picking: boolean; // a click picks, it does not draw or cut
  onPart: boolean;
  axis: string | null;
  start: XY | null;
  picture: SheetPicture | null;
  pick: (id: string) => void;
};

export const SIGNS: Record<string, [string, string]> = { level: ["—", "Level"], upright: ["|", "Upright"], parallel: ["∥", "Parallel"], square: ["∟", "Square"], equal: ["=", "Equal"], touching: ["⌒", "Touching"], on: ["●", "On the line"], middle: ["◆", "In the middle"], mirrored: ["⋈", "Mirrored"] };

const ring = (all: Piece[]): XY[] => all.flatMap((piece) => steps(piece));
const path = (all: Piece[]): XY[] => [...ring(all), along(all[all.length - 1], 1)];

export function drawnScene({ frame, drawing, shape, fresh, free, outline, picked, over, snap, raised, drawingOn, picking, onPart, axis, start, picture, pick }: Shown): SheetScene {
  const strokes: SheetScene["strokes"] = [], dots: SheetScene["dots"] = [];
  const reach = Math.max(20, ...Object.entries(drawing.curves).filter(([id]) => !isAxis(id)).flatMap(([, curve]) => pieces(drawing, curve).flatMap((piece) => [0, 0.5, 1].map((t) => { const at = along(piece, t); return Math.max(Math.abs(at.x), Math.abs(at.y)); })))) * 1.25;
  for (const [id, curve] of Object.entries(shape.curves)) {
    const tone: Tone = picked.includes(id) || axis === id ? "picked" : id === over ? "hover" : fresh.includes(id) ? "loose" : curve.helper ? "helper" : curve.fixed ? "part" : isSet(drawing, free.loose, id) ? "set" : "loose";
    // The axes go on for as long as there is something beside them.
    if (isAxis(id)) strokes.push({ tone, path: [{ x: id === "ax" ? -reach : 0, y: id === "ay" ? -reach : 0 }, { x: id === "ax" ? reach : 0, y: id === "ay" ? reach : 0 }] });
    else for (const run of runs(shape, curve)) strokes.push({ tone, path: path(run) });
  }
  if (!raised) {
    const ends = new Set(Object.values(shape.curves).filter((curve) => !curve.fixed).flatMap(pointsOf));
    for (const [id, point] of Object.entries(shape.points)) if (shown(id) && (ends.has(id) || picked.includes(id) || id === over || id === "o" || point.own)) dots.push({ at: point, tone: picked.includes(id) || id === over ? "picked" : point.fixed ? "part" : isSet(drawing, free.loose, id) && drawing.points[id] ? "set" : "loose" });
    if (snap) { for (const [from, to] of snap.guides) strokes.push({ tone: "guide", path: [from, to] }); dots.push({ at: snap.at, tone: "picked" }); }
    if (start) dots.push({ at: start, tone: "picked" });
  }
  // Once it is pulled the part itself shows what it becomes, and a tint would hide a hole.
  const fills = raised ? [] : outline.regions.map((region) => ({ outer: ring(region.outer), holes: region.holes.map(ring), on: region.on }));
  return { frame, strokes, dots, fills, signs: raised ? [] : signsOf(drawing, outline, picked, pick), through: drawingOn ? "labels" : picking ? "" : "signs", marks: raised || drawingOn || !outline.gap ? [] : [drawing.points[outline.gap.a], drawing.points[outline.gap.b]].filter(Boolean), word: snap?.word ? { at: snap.at, text: snap.word } : null, paper: onPart && !raised ? reach * 4 : 0, picture };
}

/** One sign at each thing a rule is about. */
function signsOf(drawing: Drawing, outline: Outline, picked: string[], pick: (id: string) => void): Sign[] {
  const { points, curves } = drawing, signs: Sign[] = [];
  for (const [id, rule] of Object.entries(drawing.rules)) {
    if (isSize(rule) || !SIGNS[rule.kind]) continue;
    const [text, name] = SIGNS[rule.kind], mine = rule.on.filter((one) => !points[one]?.fixed && !curves[one]?.fixed);
    const places = rule.kind === "on" || rule.kind === "middle" ? rule.on.slice(0, 1) : rule.kind === "touching" ? mine.slice(0, 1) : rule.kind === "level" || rule.kind === "upright" ? (rule.on.length === 2 ? rule.on.slice(0, 1) : rule.on) : mine;
    places.forEach((one, i) => {
      const curve = curves[one], at = points[one] ?? (rule.kind === "touching" ? joint(drawing, rule) : null) ?? middleOf(drawing, curve);
      const out = curve?.kind === "line" ? outward(outline, points[curve.a], points[curve.b], at) : null, beside = out ? { x: -out.x, y: -out.y } : { x: 0.7, y: 0.7 }; // the sizes are outside
      signs.push({ id: `${id}.${i}`, at, beside, text, name, on: picked.includes(id), press: () => pick(id) });
    });
  }
  return signs;
}
/** Square to a line, away from the area it borders, or else away from the middle of the drawing. */
function outward(outline: Outline, from: XY, to: XY, middle: XY): XY {
  const side = left(unit(minus(to, from))), at = between(from, to), into = [1, -1].map((k) => outline.regions.some((region) => region.on && region.has(plus(at, side, k * 0.02))));
  return (into[0] === into[1] ? dot(side, minus(at, middle)) >= 0 : into[1]) ? side : { x: -side.x, y: -side.y };
}

/** The point two curves share. */
function joint(drawing: Drawing, rule: Rule) {
  const [a, b] = rule.on.map((id) => (drawing.curves[id] ? pointsOf(drawing.curves[id]) : []));
  const id = a?.find((point) => b?.includes(point));
  return id ? drawing.points[id] : null;
}

type Set = (rule: Rule, value: number, id?: string) => boolean;
/** What came from a file, when the size is its width. */
const tracedOf = (drawing: Drawing, { kind, on }: Rule) => Object.values(drawing.curves).find((curve): curve is Traced => curve.kind === "traced" && kind === "distance" && on.includes(curve.a) && on.includes(curve.b));
export const sizeName = (drawing: Drawing, rule: Rule) => rule.kind === "angle" ? "Angle" : rule.kind === "diameter" ? "Diameter" : rule.kind === "radius" ? "Radius" : rule.kind === "gap" ? "Distance" : rule.kind === "across" ? "Across" : rule.kind === "up" ? "Up" : tracedOf(drawing, rule) ? "Width" : Object.values(drawing.curves).some((curve) => curve.kind === "line" && rule.on.includes(curve.a) && rule.on.includes(curve.b)) || Object.values(drawing.curves).some((curve) => curve.kind === "ellipse" && rule.on.includes(curve.a) && rule.on.includes(curve.b)) ? "Length" : "Distance";
export const sizeText = (rule: Rule, value: number) => rule.kind === "angle" ? `${Math.round(value * 100) / 100}°` : `${rule.kind === "diameter" ? "Ø " : rule.kind === "radius" ? "R " : ""}${formatLength(value)}`;

/** The sizes of a drawing on the sheet, and `extra`: what the pick measures, to be typed over. */
export function drawnDims(drawing: Drawing, outline: Outline, frame: THREE.Matrix4, pixel: number, extra: Rule | null, set: Set): Dim[] {
  const all = Object.entries(drawing.rules).filter(([, rule]) => isSize(rule) && !rule.same), mine = Object.values(drawing.curves).filter((curve) => !curve.fixed), spots = mine.flatMap(pointsOf).map((id) => drawing.points[id]);
  const middle = spots.length ? between({ x: Math.min(...spots.map((p) => p.x)), y: Math.min(...spots.map((p) => p.y)) }, { x: Math.max(...spots.map((p) => p.x)), y: Math.max(...spots.map((p) => p.y)) }) : { x: 0, y: 0 };
  const used: XY[] = [];
  const make = (id: string, rule: Rule, own?: string): Dim | null => {
    const placed = placeOf(drawing, outline, rule, middle);
    if (!placed) return null;
    const { from, to, away, beyond } = placed, world = (at: XY) => new THREE.Vector3(at.x, at.y, 0).applyMatrix4(frame), way = new THREE.Vector3(away.x, away.y, 0).transformDirection(frame), at = between(from, to);
    // A label that would lie on another one, or on the shape, is held further off.
    let gap = 24, label = beyond ? plus(from, unit(minus(from, to)), 34 * pixel) : plus(at, away, gap * pixel);
    for (let i = 0; !beyond && i < 12 && (used.some((other) => Math.abs(other.x - label.x) < 66 * pixel && Math.abs(other.y - label.y) < 23 * pixel) || outline.regions.some((region) => region.on && region.has(label))); i += 1) { gap += 14; label = plus(at, away, gap * pixel); }
    used.push(label);
    const value = measure(drawing, rule), text = sizeText(rule, value);
    return { id, from: world(from), to: world(to), away: way, gap, beyond, text, name: sizeName(drawing, rule), quiet: !own, set: (typed) => { const next = rule.kind === "angle" ? parseNumber(typed) : parseLength(typed); return next !== null && set(rule, next, own); } };
  };
  return [...all.map(([id, rule]) => make(`size.${id}`, rule, id)), ...(extra ? [make("size.pick", extra)] : [])].filter((dim): dim is Dim => dim !== null);
}

function placeOf(drawing: Drawing, outline: Outline, rule: Rule, middle: XY): { from: XY; to: XY; away: XY; beyond?: boolean } | null {
  const { points, curves } = drawing, [a, b] = rule.on, off = (from: XY, to: XY) => outward(outline, from, to, middle);
  const traced = tracedOf(drawing, rule);
  if (traced) { // under it, not through its middle
    const [p, q] = [points[traced.a], points[traced.b]], up = left(minus(q, p)), low = Math.min(...traced.paths.flatMap((path) => path.flatMap(([, ...at]) => at.filter((_, i) => i % 2))));
    return { from: plus(p, up, low), to: plus(q, up, low), away: unit({ x: -up.x, y: -up.y }) };
  }
  if (rule.kind === "distance") return { from: points[a], to: points[b], away: off(points[a], points[b]) };
  if (rule.kind === "across") { const [p, q] = [points[a], points[b]], up = p.y + q.y >= 2 * middle.y ? 1 : -1, y = up > 0 ? Math.max(p.y, q.y) : Math.min(p.y, q.y); return { from: { x: p.x, y }, to: { x: q.x, y }, away: { x: 0, y: up } }; }
  if (rule.kind === "up") { const [p, q] = [points[a], points[b]], right = p.x + q.x >= 2 * middle.x ? 1 : -1, x = right > 0 ? Math.max(p.x, q.x) : Math.min(p.x, q.x); return { from: { x, y: p.y }, to: { x, y: q.y }, away: { x: right, y: 0 } }; }
  if (rule.kind === "radius" || rule.kind === "diameter") {
    const curve = curves[a];
    if (curve?.kind === "ellipse") { const c = points[curve.c], way = left(unit(minus(points[curve.b], c))); return { from: plus(c, way, curve.r), to: plus(c, way, -curve.r), away: left(way), beyond: true }; }
    if (curve?.kind !== "circle" && curve?.kind !== "arc") return null;
    const c = points[curve.c], r = radiusOf(drawing, curve), [piece] = pieces(drawing, curve), angle = curve.kind === "circle" ? Math.PI / 4 : bearing(c, along(piece, 0.5)), way = { x: Math.cos(angle), y: Math.sin(angle) };
    return { from: plus(c, way, r), to: rule.kind === "diameter" ? plus(c, way, -r) : c, away: left(way), beyond: true };
  }
  if (rule.kind === "gap") {
    const one = curves[a], two = curves[b];
    if (one && one.kind !== "line" && two && two.kind !== "line") { const [piece] = pieces(drawing, one), [other] = pieces(drawing, two), from = along(piece, 0.5), c = points[(one as { c: string }).c], way = unit(minus(from, c)); return other ? { from, to: plus(c, way, radiusOf(drawing, two)), away: left(way) } : null; }
    const line = two as Line, base = points[line.a], along1 = unit(wayOf(drawing, line)), at = points[a] ?? middleOf(drawing, one), foot = plus(base, along1, dot(minus(at, base), along1));
    return { from: at, to: foot, away: off(at, foot) };
  }
  if (rule.kind === "angle") {
    const [p, q] = [curves[a] as Line, curves[b] as Line], u = wayOf(drawing, p), v = wayOf(drawing, q), d = cross(u, v);
    if (Math.abs(d) < 1e-9) return null;
    const meet = plus(points[p.a], u, cross(minus(points[q.a], points[p.a]), v) / d), far = Math.min(Math.hypot(u.x, u.y), Math.hypot(v.x, v.y)) * 0.35, one = plus(meet, unit(u), far), two = plus(meet, unit(v), far);
    return { from: one, to: two, away: unit(minus(between(one, two), meet)) };
  }
  return null;
}
