// Moves the points of a drawing as little as possible until every rule and size holds, and counts what is still free.

import { apart, copy, cross, dot, minus, offLine, pointsOf, radiusOf, unit, wayOf, type Arc, type Curve, type Drawing, type Line, type Rule } from "./model";

/** One number that can move: a coordinate of a point, or the radius of a circle. */
type Knob = { id: string; get: () => number; set: (value: number) => void };
type Lack = { knobs: Knob[]; off: () => number };

const BEST = 1e-9, GOOD = 1e-6; // mm a rule may be off: where it stops, and what will do
const STEP = 1e-4;

/** What a rule asks for, as numbers that have to become nought. All of them are in mm. */
function asks(drawing: Drawing, rule: Rule): Array<() => number> {
  const { points, curves } = drawing, [a, b, c] = rule.on, value = rule.value ?? 0, line = (id: string) => curves[id] as Line;
  const pair = () => (points[a] ? [points[a], points[b]] : [points[line(a).a], points[line(a).b]]);
  const span = (id: string) => Math.sqrt(apart(points[line(id).a], points[line(id).b])) || 1e-6;
  switch (rule.kind) {
    case "level": return [() => { const [p, q] = pair(); return q.y - p.y; }];
    case "upright": return [() => { const [p, q] = pair(); return q.x - p.x; }];
    case "parallel": return [() => cross(wayOf(drawing, line(a)), wayOf(drawing, line(b))) / (span(a) * span(b))];
    case "square": return [() => dot(wayOf(drawing, line(a)), wayOf(drawing, line(b))) / (span(a) * span(b))];
    case "equal": return curves[a].kind === "line" ? [() => apart(points[line(a).a], points[line(a).b]) - apart(points[line(b).a], points[line(b).b])] : [() => radiusOf(drawing, curves[a]) - radiusOf(drawing, curves[b])];
    case "touching": return [touching(drawing, curves[a], curves[b])];
    case "on": { const curve = curves[b]; return curve.kind === "line" ? [() => offLine(drawing, a, curve)] : [() => apart(points[a], points[(curve as Arc).c]) - radiusOf(drawing, curve)]; }
    case "middle": { const [p, q] = c ? [b, c] : [line(b).a, line(b).b]; return [() => points[a].x - (points[p].x + points[q].x) / 2, () => points[a].y - (points[p].y + points[q].y) / 2]; }
    case "mirrored": return [() => dot(unit(wayOf(drawing, line(c))), minus(points[b], points[a])), () => (offLine(drawing, a, line(c)) + offLine(drawing, b, line(c))) / 2];
    case "distance": return [() => apart(points[a], points[b]) - value];
    // These keep the side they are on. A size of nought has none, so any will do.
    case "across": { const side = Math.sign(points[b].x - points[a].x) || 1; return [() => (points[b].x - points[a].x) * side - value]; }
    case "up": { const side = Math.sign(points[b].y - points[a].y) || 1; return [() => (points[b].y - points[a].y) * side - value]; }
    case "gap": {
      if (curves[a] && curves[a].kind !== "line") { const side = Math.sign(radiusOf(drawing, curves[a]) - radiusOf(drawing, curves[b])) || 1; return [() => (radiusOf(drawing, curves[a]) - radiusOf(drawing, curves[b])) * side - value]; }
      const side = Math.sign(offLine(drawing, a, line(b))) || 1, off = () => offLine(drawing, a, line(b)) * side - value;
      return points[a] ? [off] : [off, () => cross(wayOf(drawing, line(a)), wayOf(drawing, line(b))) / (span(a) * span(b))];
    }
    case "radius": return [() => radiusOf(drawing, curves[a]) - value];
    case "diameter": return [() => 2 * radiusOf(drawing, curves[a]) - value];
    case "angle": {
      const side = Math.sign(cross(wayOf(drawing, line(a)), wayOf(drawing, line(b)))) || 1, turn = (value * Math.PI * side) / 180, [cos, sin] = [Math.cos(turn), Math.sin(turn)];
      return [() => { const p = wayOf(drawing, line(a)), q = wayOf(drawing, line(b)); return cross({ x: p.x * cos - p.y * sin, y: p.x * sin + p.y * cos }, q) / (span(a) * span(b)); }];
    }
  }
}

function touching(drawing: Drawing, one: Curve, two: Curve): () => number {
  const { points } = drawing;
  if (two.kind === "line") [one, two] = [two, one];
  const round = two as Arc, centre = () => points[round.c], shared = pointsOf(one).filter((id) => id !== (one as Arc).c && pointsOf(two).includes(id) && id !== round.c)[0];
  if (one.kind === "line") {
    const line = one;
    if (shared) return () => dot(minus(centre(), points[shared]), unit(wayOf(drawing, line)));
    const side = Math.sign(offLine(drawing, round.c, line)) || 1;
    return () => offLine(drawing, round.c, line) * side - radiusOf(drawing, two);
  }
  const other = one as Arc;
  if (shared) return () => { const p = minus(points[other.c], points[shared]), q = minus(centre(), points[shared]); return cross(p, q) / (Math.sqrt(Math.hypot(p.x, p.y) * Math.hypot(q.x, q.y)) || 1e-6); };
  const far = apart(points[other.c], centre()), [r, s] = [radiusOf(drawing, one), radiusOf(drawing, two)], inside = Math.abs(far - Math.abs(r - s)) < Math.abs(far - (r + s)), sign = r > s ? 1 : -1;
  return inside ? () => apart(points[other.c], centre()) - (radiusOf(drawing, one) - radiusOf(drawing, two)) * sign : () => apart(points[other.c], centre()) - radiusOf(drawing, one) - radiusOf(drawing, two);
}

/** The points and circles a rule leans on. */
function involved(drawing: Drawing, on: string[]) {
  return new Set(on.flatMap((id) => { const curve = drawing.curves[id]; return !curve ? [id] : curve.kind === "circle" || curve.kind === "ellipse" ? [id, ...pointsOf(curve)] : pointsOf(curve); }));
}

class System {
  readonly knobs: Knob[] = [];
  readonly lacks: Lack[] = [];
  private index = new Map<Knob, number>();
  constructor(readonly drawing: Drawing) {
    const byId = new Map<string, Knob[]>(), add = (id: string, knob: Knob) => { this.index.set(knob, this.knobs.length); this.knobs.push(knob); byId.set(id, [...(byId.get(id) ?? []), knob]); };
    for (const [id, point] of Object.entries(drawing.points)) if (!point.fixed) for (const axis of ["x", "y"] as const) add(id, { id, get: () => point[axis], set: (value) => { point[axis] = value; } });
    for (const [id, curve] of Object.entries(drawing.curves)) if ((curve.kind === "circle" || curve.kind === "ellipse") && !curve.fixed) add(id, { id, get: () => curve.r, set: (value) => { curve.r = value; } });
    const knobsOf = (on: string[]) => [...involved(drawing, on)].flatMap((id) => byId.get(id) ?? []);
    for (const curve of Object.values(drawing.curves)) if (curve.kind === "arc" && !curve.fixed) {
      const { points } = drawing;
      this.lacks.push({ knobs: knobsOf([curve.a, curve.b, curve.c]), off: () => apart(points[curve.a], points[curve.c]) - apart(points[curve.b], points[curve.c]) });
    }
    for (const curve of Object.values(drawing.curves)) if (curve.kind === "ellipse" && !curve.fixed) for (const axis of ["x", "y"] as const) {
      const { points } = drawing;
      this.lacks.push({ knobs: knobsOf([curve.a, curve.b, curve.c]), off: () => points[curve.c][axis] - (points[curve.a][axis] + points[curve.b][axis]) / 2 });
    }
    for (const rule of Object.values(drawing.rules)) this.lacks.push(...asks(drawing, rule).map((off) => ({ knobs: knobsOf(rule.on), off })));
  }

  offs() { return this.lacks.map((lack) => lack.off()); }

  /** How much each rule changes with each knob. */
  slopes(): Float64Array[] {
    return this.lacks.map(({ knobs, off }) => {
      const row = new Float64Array(this.knobs.length);
      for (const knob of knobs) {
        const at = knob.get();
        knob.set(at + STEP); const more = off();
        knob.set(at - STEP); const less = off();
        knob.set(at);
        row[this.index.get(knob)!] = (more - less) / (2 * STEP);
      }
      return row;
    });
  }
}

/** Solve A x = b for a symmetric positive matrix, in place. */
function cholesky(A: Float64Array[], b: number[]) {
  const n = b.length;
  for (let i = 0; i < n; i += 1) {
    for (let j = 0; j <= i; j += 1) {
      let sum = A[i][j];
      for (let k = 0; k < j; k += 1) sum -= A[i][k] * A[j][k];
      if (i === j) { if (sum <= 0) return null; A[i][i] = Math.sqrt(sum); } else A[i][j] = sum / A[j][j];
    }
  }
  const x = [...b];
  for (let i = 0; i < n; i += 1) { for (let k = 0; k < i; k += 1) x[i] -= A[i][k] * x[k]; x[i] /= A[i][i]; }
  for (let i = n - 1; i >= 0; i -= 1) { for (let k = i + 1; k < n; k += 1) x[i] -= A[k][i] * x[k]; x[i] /= A[i][i]; }
  return x;
}

const worst = (offs: number[]) => offs.reduce((most, off) => Math.max(most, Number.isFinite(off) ? Math.abs(off) : Infinity), 0);

/** Curves that have shrunk to nothing. Every rule holds for those, so it is no answer. */
const flat = (drawing: Drawing) => Object.entries(drawing.curves).flatMap(([id, curve]) => ((curve.kind === "circle" ? curve.r : curve.kind === "spline" ? 1 : curve.kind === "ellipse" ? Math.min(curve.r, apart(drawing.points[curve.a], drawing.points[curve.b])) : apart(drawing.points[curve.a], drawing.points[curve.b])) < 1e-4 ? [id] : []));

/**
 * Solve in place. Gives false, and leaves the drawing as it was, when the rules cannot all hold. What is in `held`
 * moves only when nothing else can: it is under the pointer.
 */
export function solve(drawing: Drawing, held: Iterable<string> = []): boolean {
  const stiff = new Set(held);
  return (stiff.size > 0 && settle(drawing, stiff, 0)) || settle(drawing, stiff, 1e-4);
}
/** `give` is how easily what is held moves, against 1 for the rest. */
function settle(drawing: Drawing, stiff: Set<string>, give: number): boolean {
  const system = new System(drawing), { knobs, lacks } = system, before = knobs.map((knob) => knob.get()), gone = new Set(flat(drawing));
  if (!lacks.length) return true;
  const ease = knobs.map((knob) => (stiff.has(knob.id) ? give : 1));
  let offs = system.offs(), now = worst(offs), damp = 1e-10;
  for (let round = 0; round < 80 && now > BEST; round += 1) {
    const J = system.slopes(), n = lacks.length, at = knobs.map((knob) => knob.get());
    const where = J.map((row) => { const list: number[] = []; row.forEach((value, i) => { if (value) list.push(i); }); return list; });
    let better = false;
    for (let trial = 0; trial < 12 && !better; trial += 1) {
      const A = J.map((row, i) => { const out = new Float64Array(n); for (let j = 0; j <= i; j += 1) { let sum = 0; for (const k of where[j]) sum += row[k] * ease[k] * J[j][k]; out[j] = sum; } out[i] += damp * (1 + out[i]); return out; });
      const y = cholesky(A, offs);
      if (y) {
        const move = new Float64Array(knobs.length);
        J.forEach((row, i) => { for (const k of where[i]) move[k] += row[k] * ease[k] * y[i]; });
        for (const scale of [1, 0.5, 0.2]) {
          knobs.forEach((knob, k) => knob.set(at[k] - move[k] * scale));
          const next = system.offs(), size = worst(next);
          if (size < now * (1 - 0.1 * scale) || size < BEST) { offs = next; now = size; better = true; damp = Math.max(1e-12, damp / 10); break; }
        }
      }
      if (!better) damp *= 100;
    }
    if (!better) break;
  }
  if (now <= GOOD && !flat(drawing).some((id) => !gone.has(id))) return true;
  knobs.forEach((knob, i) => knob.set(before[i]));
  return false;
}

export type Freedom = { /** How many sizes are missing. */ left: number; /** Points and circles that can still move. */ loose: Set<string> };

/** What can still move once every rule holds. */
export function freedom(drawing: Drawing): Freedom {
  const system = new System(drawing), { knobs } = system, rows = reduced(system.slopes()), pivots = new Set(rows.map((row) => row.pivot));
  const free = knobs.flatMap((_, k) => (pivots.has(k) ? [] : [k])), loose = new Set(free.map((k) => knobs[k].id));
  for (const { pivot, row } of rows) if (free.some((k) => Math.abs(row[k]) > 1e-5)) loose.add(knobs[pivot].id);
  return { left: free.length, loose };
}

function reduced(J: Float64Array[]) {
  const rows: Array<{ pivot: number; row: Float64Array }> = [];
  for (const start of J) {
    const row = start.slice();
    const size = Math.hypot(...row);
    if (size < 1e-9) continue;
    for (let k = 0; k < row.length; k += 1) row[k] /= size;
    for (const done of rows) { const by = row[done.pivot]; if (by) for (let k = 0; k < row.length; k += 1) row[k] -= by * done.row[k]; }
    let pivot = 0;
    row.forEach((value, k) => { if (Math.abs(value) > Math.abs(row[pivot])) pivot = k; });
    if (Math.abs(row[pivot]) < 1e-6) continue; // follows from the others
    const by = row[pivot];
    for (let k = 0; k < row.length; k += 1) row[k] /= by;
    for (const done of rows) { const times = done.row[pivot]; if (times) for (let k = 0; k < row.length; k += 1) done.row[k] -= times * row[k]; }
    rows.push({ pivot, row });
  }
  return rows;
}

/** True when a curve, or a point, cannot move any more. */
export function isSet(drawing: Drawing, loose: Set<string>, id: string) {
  const curve = drawing.curves[id];
  if (!curve) return !loose.has(id);
  return !((curve.kind === "circle" || curve.kind === "ellipse") && loose.has(id)) && pointsOf(curve).every((point) => !loose.has(point));
}

type Tried = { drawing: Drawing; ok: true } | { ok: false; why: "follows" | "clash" };

/** The drawing with one more rule, or why it cannot have it. */
export function withRule(drawing: Drawing, rule: Rule): Tried {
  const next = copy(drawing), before = freedom(next).left;
  next.rules[`r${next.next++}`] = rule;
  // A rule that is true already and takes no freedom away says nothing new.
  if (freedom(next).left === before && worst(asks(next, rule).map((off) => off())) < 1e-4) return { ok: false, why: "follows" };
  if (!solve(next)) return { ok: false, why: "clash" };
  if (freedom(next).left === before) return { ok: false, why: "follows" };
  return { ok: true, drawing: next };
}

/** A new value for a size. A big step is taken in small ones, so that the shape does not turn inside out. */
export function withValue(drawing: Drawing, id: string, value: number): Drawing | null {
  const { value: from = 0, on } = drawing.rules[id], arc = drawing.curves[on[0]]?.kind === "arc" ? pointsOf(drawing.curves[on[0]]) : null;
  // What need not move stays: all but the arc for a radius, and the end it was drawn from for a length.
  const still = arc ? Object.keys(drawing.points).filter((point) => !arc.includes(point)) : on.slice(0, 1).filter((point) => drawing.points[point]);
  for (const [steps, held] of [...(still.length ? [[1, still], [8, still]] : []), [1, []], [8, []], [40, []]] as Array<[number, string[]]>) {
    const next = copy(drawing);
    let ok = true;
    for (let i = 1; ok && i <= steps; i += 1) { for (const [key, rule] of Object.entries(next.rules)) if (key === id || rule.same === id) rule.value = from + ((value - from) * i) / steps; ok = held.length ? settle(next, new Set(held), 0) : solve(next); }
    if (ok && sameSense(drawing, next)) return next;
  }
  return null;
}

/** Every arc still goes round the way it did, so nothing has flipped over. */
function sameSense(before: Drawing, after: Drawing) {
  const turn = (drawing: Drawing, { a, b, c }: Arc) => { const { points } = drawing, from = minus(points[a], points[c]), to = minus(points[b], points[c]); return Math.atan2(cross(from, to), dot(from, to)); };
  return Object.entries(before.curves).every(([id, curve]) => {
    if (curve.kind !== "arc") return true;
    const [old, now] = [turn(before, curve), turn(after, after.curves[id] as Arc)];
    return Math.abs(old - now) < 2.5 || Math.abs(old) > 3 || Math.abs(now) > 3;
  });
}


