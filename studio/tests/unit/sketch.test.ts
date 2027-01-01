import { describe, expect, it } from "vitest";
import { addCurve, addPoint, addRule, along, apart, blank, measure, nearestOn, pieces, smooth, type Drawing, type Line } from "@/sketch/model";
import { areaOf, outline, toProfile } from "@/sketch/outline";
import { freedom, isSet, solve, withRule, withValue } from "@/sketch/solve";

function rectangle(drawing: Drawing, x: number, y: number, w: number, h: number) {
  const p = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]].map(([a, b]) => addPoint(drawing, { x: a, y: b }));
  const c = p.map((a, i) => addCurve(drawing, { kind: "line", a, b: p[(i + 1) % 4] }));
  c.forEach((id, i) => addRule(drawing, i % 2 ? "upright" : "level", [id]));
  return { p, c };
}
function slot(drawing: Drawing, x: number, y: number, far: number, r: number) {
  const [a, b] = [addPoint(drawing, { x, y }), addPoint(drawing, { x: x + far, y })];
  const [p, q, s, t] = [[x, y - r], [x + far, y - r], [x + far, y + r], [x, y + r]].map(([u, v]) => addPoint(drawing, { x: u, y: v }));
  const bottom = addCurve(drawing, { kind: "line", a: p, b: q }), right = addCurve(drawing, { kind: "arc", a: q, b: s, c: b }), top = addCurve(drawing, { kind: "line", a: s, b: t }), left = addCurve(drawing, { kind: "arc", a: t, b: p, c: a });
  for (const pair of [[bottom, right], [right, top], [top, left], [left, bottom]]) addRule(drawing, "touching", pair);
  addRule(drawing, "equal", [left, right]);
  addRule(drawing, "level", [bottom]);
  return { a, b, bottom, right, top, left };
}

describe("solver", () => {
  it("counts what is missing on a rectangle and takes sizes until it is set", () => {
    let d = blank();
    const { p, c } = rectangle(d, 10, 10, 50, 30);
    expect(freedom(d).left).toBe(4);
    for (const rule of [{ kind: "distance", on: [p[0], p[1]], value: 60 }, { kind: "distance", on: [p[1], p[2]], value: 40 }, { kind: "across", on: ["o", p[0]], value: 5 }, { kind: "up", on: ["o", p[0]], value: 7 }] as const) {
      const tried = withRule(d, { ...rule, on: [...rule.on] });
      if (!tried.ok) throw new Error(tried.why);
      d = tried.drawing;
    }
    const free = freedom(d);
    expect(free.left).toBe(0);
    expect(isSet(d, free.loose, c[2])).toBe(true);
    expect(d.points[p[2]].x).toBeCloseTo(65, 6);
    expect(d.points[p[2]].y).toBeCloseTo(47, 6);
    expect(withRule(d, { kind: "distance", on: [p[3], p[2]], value: 60 })).toEqual({ ok: false, why: "follows" });
    expect(withRule(d, { kind: "distance", on: [p[3], p[2]], value: 61 })).toEqual({ ok: false, why: "clash" });
  });

  it("keeps a slot a slot while its sizes change", () => {
    const d = blank(), s = slot(d, 20, 20, 30, 4);
    expect(freedom(d).left).toBe(4);
    const width = addRule(d, "diameter", [s.right], 8), far = addRule(d, "distance", [s.a, s.b], 30);
    let next = withValue(d, width, 12)!;
    next = withValue(next, far, 55)!;
    expect(apart(next.points[s.a], next.points[s.b])).toBeCloseTo(55, 6);
    expect(measure(next, { kind: "diameter", on: [s.left] })).toBeCloseTo(12, 6);
    const line = next.curves[s.top] as Line;
    expect(next.points[line.a].y - next.points[s.a].y).toBeCloseTo(6, 6);
  });

  it("drags a corner with its rules, and leaves the other corner where it is", () => {
    const d = blank(), { p } = rectangle(d, 0, 0, 40, 20);
    for (let i = 1; i <= 10; i += 1) { d.points[p[2]].x = 40 + i; d.points[p[2]].y = 20 + 2 * i; expect(solve(d, [p[2]])).toBe(true); }
    expect([d.points[p[2]].x, d.points[p[2]].y].map((v) => +v.toFixed(2))).toEqual([50, 40]);
    expect(d.points[p[1]].x).toBeCloseTo(d.points[p[2]].x, 6);
    expect(apart(d.points[p[0]], { x: 0, y: 0 })).toBeLessThan(0.01);
  });

  it("moves a shape whole when its sizes are set", () => {
    const d = blank(), { p } = rectangle(d, 0, 0, 40, 20);
    addRule(d, "distance", [p[0], p[1]], 40); addRule(d, "distance", [p[1], p[2]], 20);
    d.points[p[2]].x = 55; d.points[p[2]].y = 31;
    expect(solve(d, [p[2]])).toBe(true);
    expect(d.points[p[0]].x).toBeCloseTo(15, 2);
    expect(d.points[p[0]].y).toBeCloseTo(11, 2);
  });

  it("solves a chain of fifty lines fast enough to drag", () => {
    const d = blank(), p = Array.from({ length: 51 }, (_, i) => addPoint(d, { x: i * 5, y: (i % 2) * 5 }));
    for (let i = 0; i < 50; i += 1) { const c = addCurve(d, { kind: "line", a: p[i], b: p[i + 1] }); addRule(d, i % 2 ? "upright" : "level", [c]); addRule(d, "distance", [p[i], p[i + 1]], 6); }
    const start = performance.now();
    expect(solve(d, [p[0]])).toBe(true);
    expect(freedom(d).left).toBe(2);
    expect(performance.now() - start).toBeLessThan(150);
  });

  it("holds touching circles, angles, middles and mirrored points", () => {
    const d = blank(), a = addPoint(d, { x: 0, y: 1 }), b = addPoint(d, { x: 30, y: 0 }), e = addPoint(d, { x: 25, y: 20 }), m = addPoint(d, { x: 14, y: 2 }), c = addPoint(d, { x: 10, y: 9 }), q = addPoint(d, { x: 40, y: 10 });
    const l = addCurve(d, { kind: "line", a, b }), k = addCurve(d, { kind: "line", a, b: e }), one = addCurve(d, { kind: "circle", c, r: 5 }), two = addCurve(d, { kind: "circle", c: q, r: 12 });
    addRule(d, "angle", [l, k], 35); addRule(d, "middle", [m, l]); addRule(d, "touching", [one, l]); addRule(d, "touching", [one, two]); addRule(d, "mirrored", [a, b, "ay"]); addRule(d, "equal", [one, two]);
    expect(solve(d)).toBe(true);
    expect(measure(d, { kind: "angle", on: [l, k] })).toBeCloseTo(35, 5);
    expect(d.points[m].x).toBeCloseTo((d.points[a].x + d.points[b].x) / 2, 6);
    expect(d.points[a].x).toBeCloseTo(-d.points[b].x, 6);
    expect(apart(d.points[c], d.points[q])).toBeCloseTo(2 * measure(d, { kind: "radius", on: [one] }), 6);
  });

  it("puts everything back when the sizes cannot be true together", () => {
    const d = blank(), p = [[0, 0], [30, 0], [10, 20]].map(([x, y]) => addPoint(d, { x, y }));
    [[0, 1, 30], [1, 2, 28], [2, 0, 22]].forEach(([i, j, v]) => { addCurve(d, { kind: "line", a: p[i], b: p[j] }); addRule(d, "distance", [p[i], p[j]], v); });
    expect(solve(d)).toBe(true);
    const id = Object.keys(d.rules)[0], was = JSON.stringify(d);
    expect(withValue(d, id, 60)).toBeNull();
    expect(JSON.stringify(d)).toBe(was);
  });
});

describe("smooth curves", () => {
  it("become arcs that pass through every point without a corner", () => {
    for (const at of [[{ x: 0, y: 0 }, { x: 10, y: 15 }, { x: 30, y: 5 }, { x: 45, y: 20 }], [{ x: 0, y: 0 }, { x: 20, y: 0 }, { x: 20, y: 20 }, { x: 0, y: 20 }, { x: 0, y: 0 }]]) {
      const arcs = smooth(at);
      expect(arcs.length).toBeLessThan(60);
      for (const point of at) expect(Math.min(...arcs.map((arc) => apart(point, along(arc, nearestOn(arc, point)))))).toBeLessThan(1e-6);
      for (let i = 1; i < arcs.length; i += 1) expect(apart(along(arcs[i - 1], 1), along(arcs[i], 0))).toBeLessThan(1e-6);
    }
    const d = blank(), through = [[0, 0], [5, 5], [10, 0]].map(([x, y]) => addPoint(d, { x, y }));
    expect(pieces(d, d.curves[addCurve(d, { kind: "spline", through })]).length).toBeGreaterThan(1);
  });
});

describe("outline", () => {
  const circle = (d: Drawing, x: number, y: number, r: number) => addCurve(d, { kind: "circle", c: addPoint(d, { x, y }), r });
  const area = (d: Drawing, flips: Array<{ x: number; y: number }> = []) => outline(d, flips).loops.reduce((sum, loop) => sum + areaOf(loop), 0);
  const { PI } = Math;

  it("takes a shape inside another as a hole, and the next one inside that as material", () => {
    const d = blank();
    rectangle(d, 0, 0, 60, 40); slot(d, 20, 20, 20, 4); circle(d, 30, 20, 2);
    const slotArea = 20 * 8 + PI * 16;
    expect(area(d)).toBeCloseTo(2400 - slotArea + PI * 4, 6);
    expect(outline(d).loops).toHaveLength(3);
    expect(area(d, [{ x: 20, y: 20 }])).toBeCloseTo(2400, 6); // the slot filled in, but for nothing
  });

  it("joins shapes that overlap, without trimming", () => {
    const d = blank();
    rectangle(d, 0, 0, 60, 40); circle(d, 60, 20, 10);
    const found = outline(d);
    expect(found.regions).toHaveLength(3);
    expect(area(d)).toBeCloseTo(2400 + (PI * 100) / 2, 6);
    expect(found.loops).toHaveLength(1);
    expect(toProfile(found.loops[0])).toHaveLength(6);
    expect(area(d, [{ x: 55, y: 20 }])).toBeCloseTo(2400, 6);
    expect(area(d, [{ x: 55, y: 20 }, { x: 65, y: 20 }])).toBeCloseTo(2400 - (PI * 100) / 2, 6);
  });

  it("splits an area by a line, and leaves out what hangs loose", () => {
    const d = blank();
    rectangle(d, 0, 0, 60, 40);
    const line = (x: number, y: number, u: number, v: number) => addCurve(d, { kind: "line", a: addPoint(d, { x, y }), b: addPoint(d, { x: u, y: v }) });
    line(30, 0, 30, 40); const loose = line(10, 40, 10, 60);
    const found = outline(d);
    expect(found.regions.map((region) => region.area)).toEqual([1200, 1200]);
    expect(area(d)).toBeCloseTo(2400, 6);
    expect(found.loops[0]).toHaveLength(4);
    expect(found.stray).toEqual([loose]);
    expect(area(d, [{ x: 5, y: 5 }])).toBeCloseTo(1200, 6);
  });

  it("says where an outline is open", () => {
    const d = blank(), p = [[0, 0], [40, 0], [40, 30], [0, 30], [0.4, 1]].map(([x, y]) => addPoint(d, { x, y }));
    for (let i = 0; i < 4; i += 1) addCurve(d, { kind: "line", a: p[i], b: p[i + 1] });
    const found = outline(d);
    expect(found.loops).toHaveLength(0);
    expect(found.gap).toMatchObject({ a: p[0], b: p[4] });
    expect(found.gap!.size).toBeCloseTo(Math.hypot(0.4, 1), 9);
  });

  it("handles circles that touch, and shapes that share a side", () => {
    const d = blank();
    circle(d, 0, 0, 10); circle(d, 20, 0, 10); circle(d, 5, 0, 5);
    expect(area(d)).toBeCloseTo(PI * 200, 5); // the small one touches from inside and is part of the same shape
    const e = blank();
    rectangle(e, 0, 0, 10, 10); rectangle(e, 10, 0, 10, 10); rectangle(e, 0, 10, 20, 5);
    expect(area(e)).toBeCloseTo(300, 9);
    expect(outline(e).loops).toHaveLength(1);
    expect(outline(e).loops[0]).toHaveLength(4);
  });

  it("finds the areas of random rectangles and circles, by dropping points on them", () => {
    let seed = 7;
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let round = 0; round < 25; round += 1) {
      const d = blank();
      for (let i = 0; i < 4; i += 1) { rectangle(d, random() * 50, random() * 50, 5 + random() * 40, 5 + random() * 40); circle(d, random() * 80, random() * 80, 2 + random() * 20); }
      const found = outline(d);
      // The same total by dropping points on it.
      let hits = 0;
      const wanted = found.loops.reduce((sum, loop) => sum + areaOf(loop), 0), n = 160;
      for (let i = 0; i < n; i += 1) for (let j = 0; j < n; j += 1) if (found.regions.some((region) => region.on && region.has({ x: -25 + (i + 0.5) * (145 / n), y: -25 + (j + 0.5) * (145 / n) }))) hits += 1;
      expect(Math.abs(hits * (145 / n) ** 2 - wanted)).toBeLessThan(60);
      for (const loop of found.loops) loop.forEach((piece, i) => expect(apart(along(piece, 1), along(loop[(i + 1) % loop.length], 0))).toBeLessThan(1e-3));
    }
  });
});
