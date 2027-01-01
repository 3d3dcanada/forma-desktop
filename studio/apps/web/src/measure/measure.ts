// What can be said about one thing, or about two of them: sizes, angles and distances, each with the two places it was
// measured between so that it can be drawn on the part.

import type { Shape, V } from "./shape";

export type Reading = {
  id: string;
  name: string;
  kind: "length" | "angle" | "area";
  value: number;
  /** Measured on the mesh, so only nearly right. */
  about?: boolean;
  from?: V;
  to?: V;
};

const SAME = 1e-6, DEGREES = 180 / Math.PI;
const parallel = (a: V, b: V) => a.clone().cross(b).length() < 1e-6;

/** What one thing measures. The first is the one people ask for. */
export function sizes(shape: Shape): Reading[] {
  const { kind, radius, length, area, way, middle } = shape, out: Reading[] = [];
  if (radius && kind !== "cone" && kind !== "torus") {
    const across = shape.closed || kind !== "circle", spot = shape.spread[0], line = kind === "cylinder" && way ? middle.clone().addScaledVector(way, spot.clone().sub(middle).dot(way)) : middle, arm = spot.clone().sub(line).setLength(radius);
    out.push(across ? { id: "diameter", name: "Diameter", kind: "length", value: radius * 2, from: line.clone().sub(arm), to: line.clone().add(arm) } : { id: "radius", name: "Radius", kind: "length", value: radius, from: line.clone(), to: line.clone().add(arm) });
  }
  if (length !== null) out.push({ id: "length", name: shape.closed ? "Length around" : "Length", kind: "length", value: length, ...(kind === "line" && shape.ends ? { from: shape.ends[0], to: shape.ends[1] } : {}) });
  if (kind === "circle" && !shape.closed && radius && length) out.push({ id: "angle", name: "Angle of the arc", kind: "angle", value: (length / radius) * DEGREES });
  if (area !== null) out.push({ id: "area", name: "Area", kind: "area", value: area });
  return out;
}

/** What lies between two things. */
export function between(a: Shape, b: Shape): Reading[] {
  const out: Reading[] = [], close = closest(a, b), straight = main(a, b);
  if (straight) out.push(straight);
  // The nearest places, unless that is what has just been said.
  if (!straight || Math.abs(straight.value - close.value) > 1e-4) out.push({ id: "closest", name: straight ? "Closest" : "Distance", kind: "length", ...close });
  if (a.kind === "circle" && b.kind === "circle" && a.way && b.way && parallel(a.way, b.way)) {
    const high = Math.abs(b.middle.clone().sub(a.middle).dot(a.way));
    if (high > SAME && straight && straight.value > SAME) out.push({ id: "height", name: "Along the axis", kind: "length", value: high });
  }
  const angle = turned(a, b);
  if (angle !== null) out.push({ id: "angle", name: "Angle", kind: "angle", value: angle });
  return out;
}

/** The distance a drawing would give: square between faces, and from middle to middle for what is round. */
function main(a: Shape, b: Shape): Reading | null {
  if (a.kind !== "plane" && b.kind === "plane") { const said = main(b, a); return said && { ...said, from: said.to, to: said.from }; }
  const say = (name: string, from: V, to: V): Reading => ({ id: "distance", name, kind: "length", value: from.distanceTo(to), from, to });
  const round = (one: Shape) => ["circle", "cylinder", "cone", "torus", "sphere"].includes(one.kind);
  if (a.kind === "plane" && a.way) {
    const down = (at: V) => at.clone().addScaledVector(a.way!, -at.clone().sub(a.middle).dot(a.way!));
    if (b.kind === "plane" && b.way && parallel(a.way, b.way)) { const from = overlap(a, b); return say("Distance", down(from), from); }
    if (b.kind === "line" && b.way && Math.abs(b.way.dot(a.way)) < 1e-6) return say("Distance", down(b.middle), b.middle);
    if (b.kind === "point") return say("Distance", down(b.middle), b.middle);
    if (b.kind === "circle" && b.way && parallel(a.way, b.way)) return say("Distance", down(b.middle), b.middle);
    if (b.kind === "sphere" || (round(b) && b.way && Math.abs(b.way.dot(a.way)) < 1e-6)) { const at = b.kind === "sphere" || b.kind === "circle" ? b.middle : onAxis(b, b.spread[0]); return say("From the face to the middle", down(at), at); }
    return null;
  }
  if (a.kind === "point" && b.kind === "point") return say("Distance", a.middle, b.middle);
  if (a.kind === "line" && b.kind === "line") return a.way && b.way && parallel(a.way, b.way) ? say("Distance", a.middle, onAxis(b, a.middle)) : null;
  const centred = (one: Shape) => round(one) || one.kind === "point" || one.kind === "line";
  if (!centred(a) || !centred(b) || (!round(a) && !round(b))) return null;
  const name = round(a) && round(b) ? "Between the middles" : "To the middle", bar = (one: Shape) => one.way !== null && one.kind !== "sphere";
  // Two axes side by side are measured square to them, wherever along them the two things are.
  if (bar(a) && bar(b)) return parallel(a.way!, b.way!) ? say(name, onAxis(a, a.middle), onAxis(b, a.middle)) : null;
  if (a.kind === "circle" || a.kind === "sphere" || !bar(a)) return b.kind === "circle" || !bar(b) ? say(name, a.middle, b.middle) : say(name, a.middle, onAxis(b, a.middle));
  return b.kind === "circle" ? say(name, a.middle, b.middle) : say(name, onAxis(a, b.middle), b.middle);
}

const onAxis = (one: Shape, at: V) => one.middle.clone().addScaledVector(one.way!, at.clone().sub(one.middle).dot(one.way!));

/** A place on the second of two level faces that has the first one opposite, when there is one. */
function overlap(a: Shape, b: Shape) {
  let best = b.middle, least = Infinity;
  for (const from of [b.middle, a.middle, ...a.spread, ...b.spread]) {
    const on = b.nearest(from).at, off = a.nearest(on).at.distanceToSquared(on);
    if (off < least - 1e-9) { least = off; best = on; }
  }
  return best;
}

/** Degrees between two things that have a direction, 90 at most, or null when they run the same way or have none. */
function turned(a: Shape, b: Shape): number | null {
  if (!a.way || !b.way) return null;
  const apart = Math.atan2(a.way.clone().cross(b.way).length(), Math.abs(a.way.dot(b.way))) * DEGREES, angle = (a.kind === "plane") === (b.kind === "plane") ? apart : 90 - apart;
  return angle < SAME ? null : angle;
}

/**
 * The two nearest places. From the one to the other and back again, each time to the nearest point of the exact form, the pair
 * walks to where nothing nearer is left. It starts from several places, because a bent shape can have more than one such spot.
 */
export function closest(a: Shape, b: Shape): { value: number; from: V; to: V; about?: boolean } {
  type Pair = { from: V; to: V; far: number; about: boolean };
  const walk = (start: V, steps: number): Pair => {
    let to = b.nearest(start), from = a.nearest(to.at), far = from.at.distanceTo(to.at), last = Infinity;
    for (let i = 0; i < steps && last - far > 1e-10 && far > 1e-7; i += 1) {
      last = far;
      const ahead = jump(from.at, to.at, a, b);
      to = b.nearest(ahead ?? from.at); from = a.nearest(to.at);
      far = from.at.distanceTo(to.at);
    }
    return { from: from.at, to: to.at, far, about: !(from.exact && to.exact) };
  };
  const tries = [...a.spread, ...b.spread.map((at) => a.nearest(at).at)].map((start) => walk(start, 4)).sort((one, two) => one.far - two.far).slice(0, 4);
  const best = tries.map((pair) => walk(pair.from, 400)).sort((one, two) => one.far - two.far)[0];
  return { value: best.far < 1e-6 ? 0 : best.far, from: best.from, to: best.to, ...(best.about ? { about: true } : {}) };
}

/** Where two steps of the walk point to, so that a flat angle does not take thousands of them. Null when that is no nearer. */
function jump(from: V, to: V, a: Shape, b: Shape): V | null {
  const next = a.nearest(b.nearest(from).at).at, step = next.clone().sub(from), after = a.nearest(b.nearest(next).at).at.sub(next), one = step.length(), two = after.length();
  if (one < 1e-9 || two >= one) return null;
  const ahead = a.nearest(next.clone().addScaledVector(after, 1 / (1 - two / one))).at, far = ahead.distanceTo(b.nearest(ahead).at);
  return far < from.distanceTo(to) ? ahead : null;
}

/** How thick the wall is at a place on a face: straight in, to where the body ends. `hit` is where the mesh ends. */
export function thickness(at: V, inward: V, hit: { at: V; form: ((to: V) => V) | null }): Reading {
  let far = hit.at.clone().sub(at).dot(inward);
  if (hit.form) {
    // Down the line to the exact form: how far off it is, divided by how fast that changes.
    const off = (t: number) => { const on = at.clone().addScaledVector(inward, t), near = hit.form!(on); return { gap: on.distanceTo(near), on, near }; };
    for (let i = 0; i < 30; i += 1) {
      const { gap, on, near } = off(far);
      if (gap < 1e-9) break;
      const lean = near.sub(on).divideScalar(gap).dot(inward);
      if (Math.abs(lean) < 1e-3) break;
      far += gap / lean;
    }
  }
  return { id: "wall", name: "Wall here", kind: "length", value: far, from: at, to: at.clone().addScaledVector(inward, far), ...(hit.form ? {} : { about: true }) };
}
