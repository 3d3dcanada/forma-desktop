// Changes to what is drawn: trim, extend, round a corner, an outline at a distance, mirror, and the rules and sizes
// that what is picked can have. Every one gives a new drawing, or a sentence that says why not.

import { ORIGIN, addCurve, addPoint, addRule, along, apart, between, circleThrough, copy, cross, dot, endsOf, heading, isAxis, left, measure, minus, nearestOn, pieces, plus, pointsOf, radiusOf, sweep, unit, wayOf, type Arc, type Drawing, type Line, type Piece, type Rule, type Run, type XY } from "./model";
import { meetings } from "./outline";
import { solve } from "./solve";

export type Change = { ok: true; drawing: Drawing; made?: string[] } | { ok: false; why: string };
const no = (why: string): Change => ({ ok: false, why });
const done = (drawing: Drawing, made?: string[]): Change => (sweep(drawing), solve(drawing) ? { ok: true, drawing, made } : no("The sizes that are there do not allow it"));

const own = (drawing: Drawing) => Object.entries(drawing.curves).filter(([id]) => !isAxis(id));
/** Where other curves meet this piece, from 0 to 1 along it. */
function crossings(drawing: Drawing, id: string, piece: Piece) {
  return own(drawing).flatMap(([other, curve]) => (other === id ? [] : pieces(drawing, curve).flatMap((two) => meetings(piece, two)).map((at) => ({ other, at, t: nearestOn(piece, at) })))).sort((a, b) => a.t - b.t);
}
/** A new end on the curve that did the cutting, or that curve's own point when it is right there. */
function endAt(drawing: Drawing, at: XY, other: string) {
  const near = pointsOf(drawing.curves[other]).find((id) => apart(drawing.points[id], at) < 1e-4 && (drawing.curves[other] as Arc).c !== id);
  if (near) return near;
  const id = addPoint(drawing, at);
  if (drawing.curves[other].kind !== "spline" && drawing.curves[other].kind !== "ellipse" && drawing.curves[other].kind !== "traced") addRule(drawing, "on", [id, other]);
  return id;
}

/** Take away the part of a curve between the two crossings around a place. */
export function trim(before: Drawing, id: string, at: XY): Change {
  const drawing = copy(before), curve = drawing.curves[id];
  if (!curve || curve.fixed) return no(isAxis(id) ? "That is an axis, not a line of the drawing" : "That is an edge of the part, not of the drawing");
  if (curve.kind === "traced") return no("A drawing from a file stays as it is. Change it in the program it came from");
  if (curve.kind === "spline" || curve.kind === "ellipse") return no(curve.kind === "spline" ? "A smooth curve cannot be trimmed. Delete it, or draw it shorter" : "An ellipse cannot be trimmed. What lies inside another shape is one area with it anyway");
  const [piece] = pieces(drawing, curve), size = curve.kind === "line" ? apart(drawing.points[curve.a], drawing.points[curve.b]) : radiusOf(drawing, curve), here = nearestOn(piece, at), round = curve.kind === "circle";
  const cuts = crossings(drawing, id, piece).filter(({ t }) => round || (t * size > 1e-3 && (1 - t) * size > 1e-3));
  let low = [...cuts].reverse().find(({ t }) => t < here), high = cuts.find(({ t }) => t > here);
  if (round) {
    low ??= cuts[cuts.length - 1]; high ??= cuts[0];
    if (!low || !high || apart(low.at, high.at) < 1e-4) { delete drawing.curves[id]; return done(drawing); }
    drawing.curves[id] = { kind: "arc", a: endAt(drawing, high.at, high.other), b: endAt(drawing, low.at, low.other), c: curve.c, helper: curve.helper };
    return done(drawing);
  }
  if (!low && !high) { delete drawing.curves[id]; return done(drawing); }
  const { b } = curve, first = low && endAt(drawing, low.at, low.other), second = high && endAt(drawing, high.at, high.other);
  if (first) curve.b = first; else curve.a = second as string;
  if (first && second) {
    const rest = addCurve(drawing, { ...curve, a: second, b });
    if (curve.kind === "line") {
      const way = Object.values(drawing.rules).find((rule) => (rule.kind === "level" || rule.kind === "upright") && rule.on[0] === id);
      addRule(drawing, "on", [second, id]);
      if (way) addRule(drawing, way.kind, [rest]); else addRule(drawing, "on", [b, id]);
    } else addRule(drawing, "equal", [id, rest]);
  }
  return done(drawing);
}

/** Draw a line or an arc on to the next curve it meets, at the end nearest to a place. */
export function extend(before: Drawing, id: string, at: XY): Change {
  const drawing = copy(before), curve = drawing.curves[id];
  if (!curve || curve.fixed || (curve.kind !== "line" && curve.kind !== "arc")) return no("Click a line or an arc near the end that should grow");
  const { points } = drawing, atEnd = apart(points[curve.b], at) <= apart(points[curve.a], at), end = atEnd ? curve.b : curve.a, [piece] = pieces(drawing, curve);
  if (own(drawing).some(([other, one]) => other !== id && pointsOf(one).includes(end))) return no("That end is joined to something already");
  let far: Piece;
  if (piece.kind === "line") { const way = unit(minus(piece.b, piece.a)); far = atEnd ? { kind: "line", a: piece.b, b: plus(piece.b, way, 1e4) } : { kind: "line", a: piece.a, b: plus(piece.a, way, -1e4) }; }
  else { const rest = 2 * Math.PI - Math.abs(piece.sweep); far = atEnd ? { ...piece, from: piece.from + piece.sweep, sweep: rest } : { ...piece, sweep: -rest }; }
  const size = piece.kind === "line" ? 1e4 : piece.r, hit = crossings(drawing, id, far).find(({ t }) => t * size > 1e-3);
  if (!hit) return no("There is nothing further along for it to meet");
  const to = endAt(drawing, hit.at, hit.other);
  if (atEnd) curve.b = to; else curve.a = to;
  return done(drawing);
}

/** The two straight lines that make a corner at a point. */
function corner(drawing: Drawing, point: string): [string, string] | null {
  const lines = own(drawing).filter(([, curve]) => !curve.fixed && pointsOf(curve).includes(point));
  return lines.length === 2 && lines.every(([, curve]) => curve.kind === "line") ? [lines[0][0], lines[1][0]] : null;
}

/** Round a corner. A size that was measured from the corner still is. */
export function round(before: Drawing, point: string, radius: number): Change {
  const drawing = copy(before), pair = corner(drawing, point);
  if (!pair) return no("Click a corner where two straight lines meet");
  const [one, two] = pair.map((id) => drawing.curves[id] as Line), at = drawing.points[point], other = (line: Line) => (line.a === point ? line.b : line.a);
  const p = unit(minus(drawing.points[other(one)], at)), q = unit(minus(drawing.points[other(two)], at)), half = Math.acos(Math.max(-1, Math.min(1, dot(p, q)))) / 2;
  if (half > Math.PI / 2 - 1e-3 || half < 1e-3) return no("These two lines run on in one direction, so there is no corner");
  const back = radius / Math.tan(half), room = Math.min(apart(drawing.points[other(one)], at), apart(drawing.points[other(two)], at));
  if (back >= room - 1e-6) return no(`There is only room for a radius of ${Math.floor(room * Math.tan(half) * 100 - 1) / 100} mm here`);
  const a = addPoint(drawing, plus(at, p, back)), b = addPoint(drawing, plus(at, q, back)), c = addPoint(drawing, plus(at, unit(plus(p, q)), radius / Math.sin(half)));
  if (one.a === point) one.a = a; else one.b = a;
  if (two.a === point) two.a = b; else two.b = b;
  const arc = addCurve(drawing, cross(p, q) > 0 ? { kind: "arc", a: b, b: a, c } : { kind: "arc", a, b, c });
  addRule(drawing, "touching", [pair[0], arc]);
  addRule(drawing, "touching", [pair[1], arc]);
  if (Object.values(drawing.rules).some((rule) => rule.on.includes(point))) { addRule(drawing, "on", [point, pair[0]]); addRule(drawing, "on", [point, pair[1]]); }
  addRule(drawing, "radius", [arc], radius);
  return done(drawing, [arc]);
}

/** The curves that run on from one, end to end, in order. `turned` ones are walked from b to a. */
function chain(drawing: Drawing, id: string): { run: Array<{ id: string; turned: boolean }>; closed: boolean } {
  const all = own(drawing).filter(([, curve]) => !curve.fixed && !curve.helper), ends = (key: string) => endsOf(drawing.curves[key]) as [string, string];
  const next = (from: string, point: string) => { const meet = all.filter(([key, curve]) => key !== from && endsOf(curve)?.includes(point)); return meet.length === 1 ? meet[0][0] : null; };
  const run = [{ id, turned: false }];
  for (;;) {
    const last = run[run.length - 1], point = ends(last.id)[last.turned ? 0 : 1], more = next(last.id, point);
    if (!more) break;
    if (more === id) return { run, closed: true };
    if (run.some((one) => one.id === more)) break;
    run.push({ id: more, turned: ends(more)[1] === point });
  }
  for (;;) {
    const first = run[0], point = ends(first.id)[first.turned ? 1 : 0], more = next(first.id, point);
    if (!more || run.some((one) => one.id === more)) break;
    run.unshift({ id: more, turned: ends(more)[0] === point });
  }
  return { run, closed: false };
}

/** The same outline again at a distance, on the side of a place. The distance is one size for all of it. */
export function offset(before: Drawing, id: string, at: XY, far: number): Change {
  const drawing = copy(before), curve = drawing.curves[id];
  if (curve?.kind === "traced") return no("A drawing from a file cannot be repeated at a distance");
  if (!curve || curve.fixed || curve.kind === "spline" || curve.kind === "ellipse") return no(curve?.kind === "spline" || curve?.kind === "ellipse" ? "A smooth curve or an ellipse cannot be repeated at a distance" : "Click a line, an arc or a circle of the drawing");
  if (curve.kind === "circle") {
    const r = curve.r + (apart(drawing.points[curve.c], at) > curve.r ? far : -far);
    if (r < 0.01) return no("The circle is too small for that distance");
    const made = addCurve(drawing, { kind: "circle", c: curve.c, r });
    addRule(drawing, "diameter", [made], 2 * r);
    return done(drawing, [made]);
  }
  const { run, closed } = chain(drawing, id);
  if (run.some((one) => drawing.curves[one.id].kind === "spline")) return no("This outline has a smooth curve in it, which cannot be repeated at a distance");
  const [here] = pieces(drawing, curve), t = nearestOn(here, at), foot = along(here, t), way = here.kind === "line" ? unit(minus(here.b, here.a)) : { x: -(foot.y - here.c.y) / here.r, y: (foot.x - here.c.x) / here.r };
  const side = (cross(way, minus(at, foot)) >= 0 ? 1 : -1) * far; // to the left of the way it is walked
  const moved = run.map((one): Piece => {
    let [piece] = pieces(drawing, drawing.curves[one.id]);
    if (one.turned) piece = piece.kind === "line" ? { kind: "line", a: piece.b, b: piece.a } : { ...piece, from: piece.from + piece.sweep, sweep: -piece.sweep };
    if (piece.kind === "line") { const out = left(unit(minus(piece.b, piece.a))); return { kind: "line", a: plus(piece.a, out, side), b: plus(piece.b, out, side) }; }
    return { ...piece, r: piece.r - side * Math.sign(piece.sweep) };
  });
  if (moved.some((piece) => piece.kind === "arc" && piece.r < 0.01)) return no("A round part of it is too small for that distance");
  const wide = (piece: Piece): Piece => (piece.kind === "line" ? { kind: "line", a: plus(piece.a, minus(piece.b, piece.a), -50), b: plus(piece.b, minus(piece.b, piece.a), 50) } : { ...piece, from: 0, sweep: 2 * Math.PI });
  const joint = (one: Piece, two: Piece) => { const near = between(along(one, 1), along(two, 0)), hits = apart(along(one, 1), along(two, 0)) < 1e-6 ? [near] : meetings(wide(one), wide(two)); return hits.sort((a, b) => apart(a, near) - apart(b, near))[0] ?? null; };
  const spots: Array<XY | null> = moved.map((piece, i) => (i ? joint(moved[i - 1], piece) : closed ? joint(moved[moved.length - 1], piece) : along(piece, 0)));
  if (!closed) spots.push(along(moved[moved.length - 1], 1));
  if (spots.some((spot) => !spot)) return no("The sides do not meet again at that distance");
  const ids = spots.map((spot) => addPoint(drawing, spot as XY)), made: string[] = [];
  let size: string | undefined;
  const tie = (on: string[]) => { const rule = addRule(drawing, "gap", on, far); if (size) drawing.rules[rule].same = size; else size = rule; };
  // Without a corner between two sides there is none between their copies.
  const smooth = moved.map((piece, i) => { const next = moved[closed ? (i + 1) % moved.length : i + 1]; return Boolean(next) && Math.abs(cross(heading(piece, 1), heading(next, 0))) < 1e-6; });
  for (const [i, one] of run.entries()) {
    const source = drawing.curves[one.id] as Line | Arc, [from, to] = [ids[i], ids[closed ? (i + 1) % ids.length : i + 1]], [a, b] = one.turned ? [to, from] : [from, to];
    if (source.kind === "line") {
      const was = wayOf(drawing, source), now = minus(drawing.points[b], drawing.points[a]);
      if (dot(was, now) <= 0) return no("The outline is too small for that distance");
      made.push(addCurve(drawing, { kind: "line", a, b }));
      tie([made[i], one.id]);
    } else {
      made.push(addCurve(drawing, { kind: "arc", a, b, c: source.c }));
      const last = (i + run.length - 1) % run.length, next = (i + 1) % run.length;
      // An arc between straight sides follows from them. Any other keeps the distance itself.
      if (!((smooth[i] && moved[next].kind === "line") || (smooth[last] && moved[last].kind === "line"))) tie([made[i], one.id]);
    }
  }
  smooth.forEach((so, i) => { if (so) addRule(drawing, "touching", [made[i], made[(i + 1) % made.length]]); });
  return done(drawing, made);
}

/** The picked curves again on the other side of a line, tied to the first ones. */
export function mirror(before: Drawing, ids: string[], about: string): Change {
  const drawing = copy(before), line = drawing.curves[about], picked = ids.filter((id) => id !== about && drawing.curves[id] && !drawing.curves[id].fixed);
  if (line?.kind !== "line") return no("Click a straight line, an axis or an edge to mirror about");
  if (!picked.length) return no("Pick what to mirror first");
  const base = drawing.points[line.a], way = unit(wayOf(drawing, line)), twins = new Map<string, string>();
  const twin = (id: string) => {
    const known = twins.get(id);
    if (known) return known;
    const at = drawing.points[id], off = cross(way, minus(at, base));
    if (Math.abs(off) < 1e-6) { twins.set(id, id); return id; }
    const made = addPoint(drawing, plus(at, left(way), -2 * off));
    addRule(drawing, "mirrored", [id, made, about]);
    twins.set(id, made);
    return made;
  };
  const made = picked.flatMap((id) => {
    const curve = drawing.curves[id];
    if (curve.kind === "circle") { const c = twin(curve.c); if (c === curve.c) return []; const other = addCurve(drawing, { ...curve, c }); addRule(drawing, "equal", [id, other]); return [other]; }
    if (curve.kind === "traced") return [addCurve(drawing, { ...curve, a: twin(curve.a), b: twin(curve.b), paths: curve.paths.map((path) => path.map(([tag, ...at]) => [tag, ...at.map((value, i) => (i % 2 ? -value : value))] as Run[number])) })];
    if (pointsOf(curve).every((point) => twin(point) === point)) return [];
    if (curve.kind === "arc") return [addCurve(drawing, { ...curve, a: twin(curve.b), b: twin(curve.a), c: twin(curve.c) })];
    if (curve.kind === "ellipse") { const other = addCurve(drawing, { ...curve, a: twin(curve.a), b: twin(curve.b), c: twin(curve.c) }); addRule(drawing, "equal", [id, other]); return [other]; }
    if (curve.kind === "line") return [addCurve(drawing, { ...curve, a: twin(curve.a), b: twin(curve.b) })];
    return [addCurve(drawing, { ...curve, through: curve.through.map(twin) })];
  });
  return made.length ? done(drawing, made) : no("It lies on that line, so its other half is the same");
}

/** Make two points one. */
export function weld(before: Drawing, keep: string, gone: string): Change {
  const drawing = copy(before);
  if (drawing.points[gone].fixed) [keep, gone] = [gone, keep];
  if (drawing.points[gone].fixed) return no("Both belong to the part");
  const swap = (id: string) => (id === gone ? keep : id);
  for (const curve of Object.values(drawing.curves)) {
    if (curve.kind === "spline") curve.through = curve.through.map(swap).filter((id, i, all) => i === 0 || id !== all[i - 1]);
    else { if (curve.kind !== "circle") { curve.a = swap(curve.a); curve.b = swap(curve.b); } if (curve.kind !== "line" && curve.kind !== "traced") curve.c = swap(curve.c); }
  }
  if (Object.values(drawing.curves).some((curve) => curve.kind !== "circle" && curve.kind !== "spline" && curve.a === curve.b)) return no("A line cannot be shorter than nothing");
  for (const [id, rule] of Object.entries(drawing.rules)) { rule.on = rule.on.map(swap); if (new Set(rule.on).size < rule.on.length) delete drawing.rules[id]; }
  delete drawing.points[gone];
  return done(drawing);
}

/** Close the gap between two open ends: joined when they nearly meet, else with a line. */
export function close(before: Drawing, a: string, b: string): Change {
  const reachable = apart(before.points[a], before.points[b]) <= 1;
  if (reachable) { const joined = weld(before, a, b); if (joined.ok) return joined; }
  const drawing = copy(before), line = addCurve(drawing, { kind: "line", a, b });
  return done(drawing, [line]);
}

/** Give every curve at a shared point, or on a corner of the part, an end of its own. */
export function release(before: Drawing, point: string): Change {
  const drawing = copy(before), users = own(drawing).filter(([, curve]) => !curve.fixed && pointsOf(curve).includes(point));
  if (!users.length || (users.length < 2 && !drawing.points[point].fixed)) return no("Nothing holds this point");
  for (const [id] of drawing.points[point].fixed ? users : users.slice(1)) {
    const own = addPoint(drawing, drawing.points[point]), swap = (one: string) => (one === point ? own : one), curve = drawing.curves[id];
    if (curve.kind === "spline") curve.through = curve.through.map(swap);
    else { if (curve.kind !== "circle") { curve.a = swap(curve.a); curve.b = swap(curve.b); } if (curve.kind !== "line" && curve.kind !== "traced") curve.c = swap(curve.c); }
  }
  return done(drawing);
}

// ---- what can be said about the picks ----

export type Offer = { label: string; about: string; rule?: Rule; run?: (drawing: Drawing) => Change };

export function offers(drawing: Drawing, picks: string[]): Offer[] {
  const { points, curves, rules } = drawing, out: Offer[] = [];
  const spots = picks.filter((id) => points[id]), lines = picks.filter((id) => curves[id]?.kind === "line"), rounds = picks.filter((id) => curves[id]?.kind === "circle" || curves[id]?.kind === "arc");
  const say = (label: string, about: string, kind: Rule["kind"], on: string[]) => { if (!Object.values(rules).some((rule) => rule.kind === kind && rule.on.length === on.length && rule.on.every((id) => on.includes(id)))) out.push({ label, about, rule: { kind, on } }); };
  if (picks.length === 1 && lines.length === 1 && !curves[lines[0]].fixed) { say("Level", "Keep the line level", "level", lines); say("Upright", "Keep the line upright", "upright", lines); }
  if (picks.length === 1 && spots.length === 1) {
    const [id] = spots, uses = Object.values(curves).filter((curve) => !curve.fixed && pointsOf(curve).includes(id)).length;
    if (uses > 1 || (uses && points[id].fixed)) out.push({ label: "Let go", about: "Take apart what is joined here", run: (now) => release(now, id) });
  }
  if (picks.length === 2) {
    const [a, b] = picks;
    if (lines.length === 2) { say("Parallel", "Keep the lines parallel", "parallel", picks); say("Square", "Keep the lines at 90 degrees", "square", picks); say("Equal", "Keep the lines equally long", "equal", picks); }
    if (rounds.length === 2) {
      say("Equal", "Keep them equally wide", "equal", picks);
      say("Touching", "Let them touch without a corner", "touching", picks);
      const [p, q] = picks.map((id) => (curves[id] as Arc).c);
      if (p !== q) out.push({ label: "Same middle", about: "Put one around the other", run: (now) => weld(now, p, q) });
    }
    if (lines.length === 1 && rounds.length === 1) say("Touching", "Let the line run into the arc without a corner", "touching", [lines[0], rounds[0]]);
    if (spots.length === 2) { say("Level", "Keep the points at one height", "level", picks); say("Upright", "Keep the points above each other", "upright", picks); out.push({ label: "Together", about: "Make the two points one", run: (now) => weld(now, a, b) }); }
    if (spots.length === 1 && lines.length === 1 && !pointsOf(curves[lines[0]]).includes(spots[0])) { say("On the line", "Keep the point on the line", "on", [spots[0], lines[0]]); say("In the middle", "Keep the point in the middle of the line", "middle", [spots[0], lines[0]]); }
    if (spots.length === 1 && rounds.length === 1 && !pointsOf(curves[rounds[0]]).includes(spots[0])) say("On the curve", "Keep the point on the curve", "on", [spots[0], rounds[0]]);
  }
  if (picks.length === 3 && spots.length === 2 && lines.length === 1) say("Mirrored", "Keep the points on opposite sides of the line", "mirrored", [...spots, lines[0]]);
  return out;
}

/** The size a pick, or two, can have, with what it measures now. `at` is where the label goes, and picks the way it is measured. */
export function sizeOf(drawing: Drawing, picks: string[], at?: XY): Rule | null {
  const { points, curves } = drawing, made = (rule: Omit<Rule, "value">): Rule | null => { const value = measure(drawing, rule); return value > 1e-6 ? { ...rule, value } : null; };
  if (picks.length === 1) {
    const curve = curves[picks[0]];
    if (!curve || isAxis(picks[0]) || curve.fixed) return null;
    if (curve.kind === "line" || curve.kind === "traced") return made({ kind: "distance", on: [curve.a, curve.b] });
    if (curve.kind === "circle") return made({ kind: "diameter", on: picks });
    if (curve.kind === "ellipse") return made(Object.values(drawing.rules).some((rule) => rule.kind === "distance" && rule.on.includes(curve.a) && rule.on.includes(curve.b)) ? { kind: "diameter", on: picks } : { kind: "distance", on: [curve.a, curve.b] }); // first the one axis, then the other
    if (curve.kind === "arc") { const [piece] = pieces(drawing, curve); return made({ kind: piece.kind === "arc" && piece.sweep > Math.PI - 1e-4 ? "diameter" : "radius", on: picks }); }
    return null;
  }
  if (picks.length !== 2 || picks[0] === picks[1]) return null;
  const spot = (id: string) => (points[id] ? id : curves[id] && curves[id].kind !== "line" && curves[id].kind !== "spline" && curves[id].kind !== "traced" ? (curves[id] as Arc).c : null), [p, q] = picks.map(spot), lines = picks.filter((id) => curves[id]?.kind === "line");
  if (p && q) {
    if (p === q) return null;
    const [a, b] = [points[p], points[q]], low = { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y) }, high = { x: Math.max(a.x, b.x), y: Math.max(a.y, b.y) };
    if (high.x - low.x < 1e-6 || high.y - low.y < 1e-6) return made({ kind: "distance", on: [p, q] });
    // Pulled out above or below it is measured across, to the side it is measured upwards, and in between straight.
    if (at && at.x > low.x && at.x < high.x && (at.y > high.y || at.y < low.y)) return made({ kind: "across", on: [p, q] });
    if (at && at.y > low.y && at.y < high.y && (at.x > high.x || at.x < low.x)) return made({ kind: "up", on: [p, q] });
    return made({ kind: "distance", on: [p, q] });
  }
  if (lines.length === 1 && (p || q)) { const id = (p ?? q) as string; return pointsOf(curves[lines[0]]).includes(id) && !isAxis(lines[0]) ? null : made({ kind: "gap", on: [id, lines[0]] }); }
  if (lines.length === 2) {
    const [a, b] = lines.map((id) => unit(wayOf(drawing, curves[id] as Line)));
    if (Math.abs(cross(a, b)) > 1e-6) return made({ kind: "angle", on: lines });
    const [one, two] = curves[lines[0]].fixed ? [lines[1], lines[0]] : lines;
    return made({ kind: "gap", on: [one, two] });
  }
  return null;
}

/** Sizes that set all that is still loose: how long, how wide, and how far from the middle. */
export function missing(drawing: Drawing, left: (drawing: Drawing) => number): Drawing {
  let now = copy(drawing), free = left(now);
  const offer = (rule: Rule | null) => {
    if (!free || !rule || !(measure(now, rule) > 1e-6)) return;
    const next = copy(now);
    addRule(next, rule.kind, rule.on, Math.round(measure(now, rule) * 100) / 100 || measure(now, rule));
    const then = left(next);
    if (then < free && solve(next)) { now = next; free = then; }
  };
  const mine = Object.entries(now.curves).filter(([, curve]) => !curve.fixed);
  for (const [id, curve] of mine) if (curve.kind !== "spline") { offer(sizeOf(now, [id])); if (curve.kind === "ellipse") offer(sizeOf(now, [id])); }
  const spots = [...new Set([...mine.flatMap(([, curve]) => (curve.kind === "circle" || curve.kind === "arc" ? [curve.c, ...pointsOf(curve)] : pointsOf(curve))), ...Object.entries(now.points).flatMap(([id, point]) => (point.own ? [id] : []))])].sort((a, b) => apart(now.points[a], now.points[ORIGIN]) - apart(now.points[b], now.points[ORIGIN]));
  for (const id of spots) for (const kind of ["across", "up"] as const) offer({ kind, on: [ORIGIN, id] });
  for (const id of spots) for (const axis of ["ax", "ay"]) if (free && Math.abs(now.points[id][axis === "ax" ? "y" : "x"]) < 1e-6) { const next = copy(now); addRule(next, "on", [id, axis]); const then = left(next); if (then < free && solve(next)) { now = next; free = then; } }
  return now;
}

/** A drawing for a step that has only its outline: made by an agent, or before drawings were kept. */
export function fromProfiles(drawing: Drawing, profiles: unknown[], open = false): Drawing {
  const { points } = drawing, spot = (x: number, y: number) => Object.keys(points).find((id) => /^p/.test(id) && apart(points[id], { x, y }) < 0.05) ?? addPoint(drawing, { x, y });
  for (const loop of profiles as Array<Array<Array<string | number>>>) {
    const items = loop.map((item) => (typeof item[0] === "string" ? { tag: item[0].toUpperCase(), at: item.slice(1).map(Number) } : { tag: "L", at: item.map(Number) }));
    if (items.length < 2) continue;
    const end = (at: number[]): XY => ({ x: at[at.length - 2], y: at[at.length - 1] }), start = end(items[0].at), last = end(items[items.length - 1].at), made: string[] = [];
    const arcs = items.slice(1).map(({ tag, at }, i) => (tag === "A" ? circleThrough(end(items[i].at), { x: at[0], y: at[1] }, end(at)) : null));
    if (arcs.length && arcs.every((arc) => arc && apart(arc.c, arcs[0]!.c) < 1e-3) && apart(start, last) < 0.05) { addCurve(drawing, { kind: "circle", c: spot(arcs[0]!.c.x, arcs[0]!.c.y), r: arcs[0]!.r }); continue; }
    let from = spot(start.x, start.y);
    const line = (to: string) => { if (to !== from) made.push(addCurve(drawing, { kind: "line", a: from, b: to })); };
    items.slice(1).forEach(({ tag, at }, i) => {
      const to = spot(end(at).x, end(at).y), found = arcs[i];
      if (tag !== "A" || !found) line(to);
      else { const left = cross(minus(points[to], points[from]), minus({ x: at[0], y: at[1] }, points[from])) < 0, c = spot(found.c.x, found.c.y); made.push(addCurve(drawing, left ? { kind: "arc", a: from, b: to, c } : { kind: "arc", a: to, b: from, c })); }
      from = to;
    });
    if (!open) line(spot(start.x, start.y));
    obvious(drawing, made);
  }
  solve(drawing);
  return drawing;
}

/** The rules that a finished outline shows: level, upright, and arcs that run on without a corner. */
function obvious(drawing: Drawing, made: string[]) {
  made.forEach((id, i) => {
    const curve = drawing.curves[id];
    if (curve.kind === "line") { const way = unit(wayOf(drawing, curve)); if (Math.abs(way.y) < 1e-5) addRule(drawing, "level", [id]); else if (Math.abs(way.x) < 1e-5) addRule(drawing, "upright", [id]); }
    const next = made[(i + 1) % made.length], other = drawing.curves[next];
    if (next === id || (curve.kind === "line" && other.kind === "line")) return;
    const shared = (endsOf(curve) ?? []).find((point) => endsOf(other)?.includes(point));
    if (!shared) return;
    const ways = [curve, other].map((one) => (one.kind === "line" ? unit(wayOf(drawing, one)) : left(unit(minus(drawing.points[shared], drawing.points[(one as Arc).c])))));
    if (Math.abs(cross(ways[0], ways[1])) < 1e-4) addRule(drawing, "touching", [id, next]);
  });
}
