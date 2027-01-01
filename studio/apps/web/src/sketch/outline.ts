// From loose curves to closed areas: where curves cross, which areas they enclose, and where an outline is still open.

import { TURN, along, apart, cross, dot, endsOf, heading, lengthOf, long, minus, nearestOn, pieces, plus, runs, unit, type Drawing, type Piece, type Run, type XY } from "./model";

const SAME = 1e-4; // mm: two places this close are one
const TOUCH = 1e-5; // mm a curve may miss another by and still touch it

const within = (piece: Piece, at: XY): number | null => { const t = nearestOn(piece, at); return apart(along(piece, t), at) < SAME ? t : null; };

/** Every place where two pieces meet. For two that lie on top of each other these are the ends of the shared part. */
export function meetings(one: Piece, two: Piece): XY[] {
  const found: XY[] = [];
  if (one.kind === "line" && two.kind === "line") {
    const p = minus(one.b, one.a), q = minus(two.b, two.a), d = cross(p, q);
    if (Math.abs(d) > 1e-9 * long(p) * long(q)) found.push(plus(one.a, p, cross(minus(two.a, one.a), q) / d));
    else found.push(one.a, one.b, two.a, two.b);
  } else if (one.kind === "arc" && two.kind === "arc") {
    const far = apart(one.c, two.c);
    if (far < TOUCH) { if (Math.abs(one.r - two.r) < TOUCH) found.push(along(one, 0), along(one, 1), along(two, 0), along(two, 1)); }
    else {
      const way = unit(minus(two.c, one.c)), x = (far * far + one.r * one.r - two.r * two.r) / (2 * far), touch = Math.min(Math.abs(far - one.r - two.r), Math.abs(far - Math.abs(one.r - two.r))) < TOUCH;
      const h = touch ? 0 : Math.sqrt(one.r * one.r - x * x), base = plus(one.c, way, touch ? Math.sign(x) * one.r : x);
      if (h === 0) found.push(base); else if (h > 0) found.push(plus(base, { x: -way.y, y: way.x }, h), plus(base, { x: way.y, y: -way.x }, h));
    }
  } else {
    const [line, arc] = one.kind === "line" ? [one, two as Piece & { kind: "arc" }] : [two as Piece & { kind: "line" }, one as Piece & { kind: "arc" }];
    const way = unit(minus(line.b, line.a)), foot = plus(line.a, way, dot(minus(arc.c, line.a), way)), off = apart(foot, arc.c), h = Math.abs(off - arc.r) < TOUCH ? 0 : Math.sqrt(arc.r * arc.r - off * off);
    if (h === 0) found.push(foot); else if (h > 0) found.push(plus(foot, way, h), plus(foot, way, -h));
  }
  return found.filter((at) => within(one, at) !== null && within(two, at) !== null);
}

export const part = (piece: Piece, from: number, to: number): Piece => piece.kind === "line" ? { kind: "line", a: along(piece, from), b: along(piece, to) } : { ...piece, from: piece.from + piece.sweep * from, sweep: piece.sweep * (to - from) };
const back = (piece: Piece): Piece => piece.kind === "line" ? { kind: "line", a: piece.b, b: piece.a } : { ...piece, from: piece.from + piece.sweep, sweep: -piece.sweep };

type Half = { piece: Piece; from: number; to: number; twin: number; loop: number };
type Loop = { halves: number[]; area: number; flat: XY[]; group: number };
type Region = { outer: Piece[]; holes: Piece[][]; area: number; on: boolean; has: (at: XY) => boolean };
export type Outline = {
  regions: Region[];
  /** The edge of all chosen areas, as the service takes it. */
  loops: Piece[][];
  /** Ends that meet nothing: point ids with their place. */
  ends: Array<{ id: string; at: XY }>;
  /** The two open ends nearest to each other. */
  gap: { a: string; b: string; size: number } | null;
  /** Curves that enclose nothing. */
  stray: string[];
};

/** A piece as short straight steps, without its last point. */
export function steps(piece: Piece, turn = 0.12): XY[] {
  if (piece.kind === "line") return [piece.a];
  const n = Math.max(2, Math.ceil(Math.abs(piece.sweep) / turn));
  return Array.from({ length: n }, (_, i) => along(piece, i / n));
}
/** Around a piece, with room to touch: left, low, right, high. An arc counts as its whole circle when it bends far. */
function boxOf(piece: Piece) {
  const [a, b] = [along(piece, 0), along(piece, 1)], wide = piece.kind === "line" ? 0 : Math.abs(piece.sweep) > Math.PI / 2 ? 2 * piece.r : piece.r * (1 - Math.cos(piece.sweep / 2)), room = wide + SAME;
  return [Math.min(a.x, b.x) - room, Math.min(a.y, b.y) - room, Math.max(a.x, b.x) + room, Math.max(a.y, b.y) + room];
}
const flatten = (loop: Piece[]) => loop.flatMap((piece) => steps(piece));
function inside(flat: XY[], at: XY) {
  let odd = false;
  for (let i = 0, j = flat.length - 1; i < flat.length; j = i, i += 1) {
    const a = flat[i], b = flat[j];
    if (a.y > at.y !== b.y > at.y && at.x < ((b.x - a.x) * (at.y - a.y)) / (b.y - a.y) + a.x) odd = !odd;
  }
  return odd;
}
/** Exact, arcs included. Positive for anticlockwise. */
export function areaOf(loop: Piece[]) {
  return loop.reduce((sum, piece) => {
    const a = along(piece, 0), b = along(piece, 1);
    return sum + cross(a, b) / 2 + (piece.kind === "arc" ? (piece.r * piece.r * (piece.sweep - Math.sin(piece.sweep))) / 2 : 0);
  }, 0);
}

/**
 * Areas come from the crossings alone, so overlapping shapes need no trimming: together they are one area. A shape
 * inside another is a hole. `flips` are places where the person chose the other way round.
 */
export function outline(drawing: Drawing, flips: XY[] = []): Outline {
  // Every curve in pieces, a whole circle as two halves.
  const own = Object.entries(drawing.curves).filter(([, curve]) => !curve.helper && !curve.fixed);
  const list = own.flatMap(([id, curve]) => pieces(drawing, curve).flatMap((piece) => (piece.kind === "arc" && Math.abs(piece.sweep) > TURN - 1e-6 ? [part(piece, 0, 0.5), part(piece, 0.5, 1)] : [piece])).map((piece) => ({ id, piece }))).filter(({ piece }) => lengthOf(piece) > SAME);
  const cuts = list.map(() => [0, 1]);
  const boxes = list.map(({ piece }) => boxOf(piece)), far = (a: number[], b: number[]) => a[0] > b[2] || b[0] > a[2] || a[1] > b[3] || b[1] > a[3]; // most of a large drawing lies nowhere near the rest
  for (let i = 0; i < list.length; i += 1) for (let j = i + 1; j < list.length; j += 1) if (!far(boxes[i], boxes[j])) for (const at of meetings(list[i].piece, list[j].piece)) { cuts[i].push(nearestOn(list[i].piece, at)); cuts[j].push(nearestOn(list[j].piece, at)); }

  // The net of places and what runs between them.
  const spots: XY[] = [], halves: Half[] = [], owner: string[] = [];
  const spot = (at: XY) => { const known = spots.findIndex((other) => apart(other, at) < SAME); return known >= 0 ? known : spots.push(at) - 1; };
  list.forEach(({ id, piece }, i) => {
    const at = cuts[i].sort((a, b) => a - b), size = lengthOf(piece), keep = at.filter((t, k) => k === 0 || (t - at[k - 1]) * size > SAME);
    if ((1 - keep[keep.length - 1]) * size <= SAME) keep[keep.length - 1] = 1; else keep.push(1);
    for (let k = 1; k < keep.length; k += 1) {
      const some = part(piece, keep[k - 1], keep[k]), from = spot(along(some, 0)), to = spot(along(some, 1)), middle = along(some, 0.5);
      if (from === to && lengthOf(some) < 3 * SAME) continue;
      if (halves.some((half) => ((half.from === from && half.to === to) || (half.from === to && half.to === from)) && apart(along(half.piece, 0.5), middle) < SAME)) continue; // drawn twice
      const n = halves.length;
      halves.push({ piece: some, from, to, twin: n + 1, loop: -1 }, { piece: back(some), from: to, to: from, twin: n, loop: -1 });
      owner.push(id, id);
    }
  });

  const count = new Array<number>(spots.length).fill(0);
  halves.forEach((half) => { count[half.from] += 1; });
  const ends = spots.flatMap((at, i) => (count[i] === 1 ? own.flatMap(([, curve]) => (endsOf(curve) ?? []).filter((id) => apart(drawing.points[id], at) < SAME)).slice(0, 1).map((id) => ({ id, at })) : []));
  let gap: Outline["gap"] = null;
  ends.forEach((one, i) => ends.slice(i + 1).forEach((two) => { const size = apart(one.at, two.at); if (!gap || size < gap.size) gap = { a: one.id, b: two.id, size }; }));

  // Loose ends enclose nothing.
  const live = halves.map(() => true);
  for (let more = true; more;) { more = false; halves.forEach((half, i) => { if (live[i] && count[half.from] === 1) { live[i] = live[half.twin] = false; count[half.from] -= 1; count[half.to] -= 1; more = true; } }); }

  // Round every place the leaving halves in order, by direction and then by how they bend.
  const around = spots.map(() => [] as number[]);
  halves.forEach((half, i) => { if (live[i]) around[half.from].push(i); });
  const bend = (piece: Piece) => (piece.kind === "arc" ? Math.sign(piece.sweep) / piece.r : 0);
  const angles = halves.map((half) => { const way = heading(half.piece, 0), angle = Math.atan2(way.y, way.x); return angle < -Math.PI + 1e-6 ? angle + TURN : angle; });
  around.forEach((out) => out.sort((a, b) => (Math.abs(angles[a] - angles[b]) > 1e-5 ? angles[a] - angles[b] : bend(halves[a].piece) - bend(halves[b].piece))));
  const turn = (half: number) => { const out = around[halves[half].to], at = out.indexOf(halves[half].twin); return out[(at + out.length - 1) % out.length]; };

  const loops: Loop[] = [], group = spots.map((_, i) => i), root = (i: number): number => (group[i] === i ? i : (group[i] = root(group[i])));
  halves.forEach((half, i) => { if (live[i]) group[root(half.from)] = root(half.to); });
  halves.forEach((half, i) => {
    if (!live[i] || half.loop >= 0) return;
    const run: number[] = [];
    for (let at = i; halves[at].loop < 0; at = turn(at)) { halves[at].loop = loops.length; run.push(at); }
    const own = run.map((at) => halves[at].piece);
    loops.push({ halves: run, area: areaOf(own), flat: flatten(own), group: root(half.from) });
  });

  // Which area every separate shape lies in, and so whether it is material or a hole.
  const faces = loops.filter((loop) => loop.area > SAME * SAME), edges = loops.filter((loop) => loop.area <= SAME * SAME);
  const parent = new Map(edges.map((edge) => [edge, faces.filter((face) => face.group !== edge.group && face.area > -edge.area && inside(face.flat, edge.flat[0])).sort((a, b) => a.area - b.area)[0] ?? null]));
  const depth = (loop: Loop): number => { const up = parent.get(edges.find((edge) => edge.group === loop.group)!); return up ? depth(up) + 1 : 0; };
  const regions = faces.map((face): Region & { face: Loop } => {
    const holes = edges.filter((edge) => parent.get(edge) === face), has = (at: XY) => inside(face.flat, at) && !holes.some((hole) => inside(hole.flat, at));
    return { face, outer: face.halves.map((i) => halves[i].piece), holes: holes.map((hole) => hole.halves.map((i) => halves[i].piece)), area: face.area + holes.reduce((sum, hole) => sum + hole.area, 0), on: (depth(face) % 2 === 0) !== (flips.filter(has).length % 2 === 1), has };
  });

  // The edge of what is chosen: halves with material on their left and none on their right.
  const filled = (i: number) => { const loop = loops[halves[i].loop], face = loop.area > SAME * SAME ? loop : parent.get(loop); return Boolean(face && regions.find((region) => region.face === face)?.on); };
  const rim = halves.map((half, i) => live[i] && filled(i) && !filled(half.twin)), done = halves.map(() => false), result: Piece[][] = [];
  halves.forEach((_, i) => {
    if (!rim[i] || done[i]) return;
    const run: Piece[] = [];
    for (let at = i; !done[at];) {
      done[at] = true;
      run.push(halves[at].piece);
      const out = around[halves[at].to];
      let k = out.indexOf(halves[at].twin);
      do k = (k + out.length - 1) % out.length; while (!rim[out[k]]);
      at = out[k];
    }
    result.push(joined(run));
  });
  const useful = new Set(halves.flatMap((_, i) => (live[i] ? [owner[i]] : [])));
  return { regions, loops: result, ends, gap, stray: own.flatMap(([id]) => (useful.has(id) ? [] : [id])) };
}

/** The curves as one line to follow from end to end, or null when they fork or lie apart. */
export function pathOf(drawing: Drawing): { line: Piece[]; closed: boolean } | null {
  const rest = Object.values(drawing.curves).filter((curve) => !curve.helper && !curve.fixed).flatMap((curve) => runs(drawing, curve));
  let line = rest.shift();
  if (!line) return null;
  const head = (run: Piece[]) => along(run[0], 0), tail = (run: Piece[]) => along(run[run.length - 1], 1), turned = (run: Piece[]) => [...run].reverse().map(back);
  while (rest.length) {
    const [from, to]: XY[] = [head(line), tail(line)], next = rest.findIndex((run) => [head(run), tail(run)].some((end) => apart(end, from) < SAME || apart(end, to) < SAME));
    if (next < 0 || apart(from, to) < SAME) return null;
    const [run] = rest.splice(next, 1);
    line = apart(head(run), to) < SAME ? [...line, ...run] : apart(tail(run), to) < SAME ? [...line, ...turned(run)] : apart(tail(run), from) < SAME ? [...run, ...line] : [...turned(run), ...line];
  }
  if (line.length === 1 && line[0].kind === "arc" && Math.abs(line[0].sweep) > TURN - 1e-6) line = [part(line[0], 0, 0.5), part(line[0], 0.5, 1)];
  return { line, closed: apart(head(line), tail(line)) < SAME };
}

/** Put back together what a crossing had split. */
function joined(run: Piece[]) {
  const one = (a: Piece, b: Piece): Piece | null => {
    if (a.kind === "line" && b.kind === "line") return Math.abs(cross(unit(minus(a.b, a.a)), unit(minus(b.b, b.a)))) < 1e-8 ? { kind: "line", a: a.a, b: b.b } : null;
    if (a.kind === "arc" && b.kind === "arc" && apart(a.c, b.c) < SAME && Math.abs(a.r - b.r) < SAME && Math.sign(a.sweep) === Math.sign(b.sweep) && Math.abs(a.sweep + b.sweep) < TURN * 0.75) return { ...a, sweep: a.sweep + b.sweep };
    return null;
  };
  const out: Piece[] = [];
  for (const piece of run) { const both = out.length ? one(out[out.length - 1], piece) : null; if (both) out[out.length - 1] = both; else out.push(piece); }
  const round = out.length > 2 ? one(out[out.length - 1], out[0]) : null;
  if (round) { out[0] = round; out.pop(); }
  return out;
}

export type Command = Run[number];
const tidy = (value: number) => { const r = Math.round(value * 1e6) / 1e6; return Object.is(r, -0) ? 0 : r; };

/** Whether two outlines are the same, but for how their numbers were rounded. */
export function alike(one: unknown, two: unknown): boolean {
  if (typeof one === "number" && typeof two === "number") return Math.abs(one - two) < 1e-5;
  return Array.isArray(one) && Array.isArray(two) ? one.length === two.length && one.every((item, i) => alike(item, two[i])) : one === two;
}

export function toProfile(loop: Piece[], open = false): Command[] {
  const start = along(loop[0], 0), out: Command[] = [["L", tidy(start.x), tidy(start.y)]];
  loop.forEach((piece, i) => {
    const end = along(piece, 1), middle = along(piece, 0.5);
    if (piece.kind === "arc") out.push(["A", tidy(middle.x), tidy(middle.y), tidy(end.x), tidy(end.y)]);
    else if (open || i < loop.length - 1) out.push(["L", tidy(end.x), tidy(end.y)]); // the last straight side closes by itself
  });
  return out;
}

