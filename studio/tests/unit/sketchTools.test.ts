import { describe, expect, it } from "vitest";
import { close, extend, fromProfiles, mirror, missing, offers, offset, release, round, sizeOf, trim, weld, type Change } from "@/sketch/change";
import { KITS, type DrawId, type Typed } from "@/sketch/draw";
import { begun, beside, cornerOf, withShape, type Laid, type Shape } from "@/sketch/laid";
import { addCurve, addPoint, apart, blank, lean, type Arc, type Drawing } from "@/sketch/model";
import { areaOf, outline, toProfile } from "@/sketch/outline";
import { snap, under, type Snap } from "@/sketch/snap";
import { freedom, solve, withRule, withValue } from "@/sketch/solve";

const { PI } = Math, OPTIONS = { middle: false, sides: 6 };
const at = (x: number, y: number): Snap => ({ at: { x, y }, rules: [], guides: [] });
/** Draw as the tool does: the last click moved to fit what was typed. */
function draw(drawing: Drawing, tool: DrawId, clicks: Array<[number, number] | Snap>, typed: Typed = {}, options = OPTIONS) {
  const kit = KITS[tool], spots = clicks.map((one) => (Array.isArray(one) ? at(...one) : one)), last = spots.length - 1;
  spots[last] = { ...spots[last], at: kit.place(spots.map((one) => one.at), typed, options) };
  const made = kit.make(drawing, spots, typed, options);
  expect(solve(drawing)).toBe(true);
  return made;
}
const area = (d: Drawing) => outline(d).loops.reduce((sum, loop) => sum + areaOf(loop), 0);
const got = (change: Change) => { if (!change.ok) throw new Error(change.why); return change.drawing; };
const why = (change: Change) => (change.ok ? null : change.why);
const loose = (d: Drawing) => freedom(d).left;

describe("drawing", () => {
  it("makes each shape with the sizes typed, and nothing loose but its place", () => {
    const cases: Array<[DrawId, Array<[number, number]>, Typed, number, number]> = [
      ["rectangle", [[10, 10], [3, 40]], { width: 60, height: 40 }, 2400, 2],
      ["circle", [[10, 10], [13, 14]], { diameter: 12 }, 36 * PI, 2],
      ["slot", [[10, 10], [33, 11], [20, 15]], { width: 8 }, NaN, 4],
      ["polygon", [[10, 10], [10, 4]], { width: 10 }, 50 * Math.sqrt(3), 2],
    ];
    for (const [tool, clicks, typed, wanted, left] of cases) {
      const d = blank();
      draw(d, tool, clicks, typed);
      if (wanted) expect(area(d), tool).toBeCloseTo(wanted, 5);
      expect(loose(d), tool).toBe(left);
    }
    const d = blank();
    draw(d, "rectangle", [{ ...at(0, 0), point: "o" }, [20, 10]], { width: 50, height: 30 }, { middle: true, sides: 6 });
    expect(loose(d)).toBe(0);
    expect(under(d, { x: -25, y: -15 }, 0.1)).toMatch(/^p/);
  });

  it("draws arcs through a place, on either side, and by radius", () => {
    for (const [through, sweep] of [[[10, 4], "small"], [[10, -4], "small"], [[10, 25], "large"]] as Array<[[number, number], string]>) {
      const d = blank(), [id] = draw(d, "arc", [[0, 0], [20, 0], through], { radius: 12 }), arc = d.curves[id] as Arc, r = apart(d.points[arc.c], d.points[arc.a]);
      expect(r).toBeCloseTo(12, 6);
      const top = Math.sign(through[1]) * (sweep === "small" ? 12 - Math.sqrt(144 - 100) : 12 + Math.sqrt(144 - 100));
      expect(under(d, { x: 10, y: top }, 0.01)).toBe(id);
      expect(under(d, { x: 10, y: -top }, 0.01)).toBeNull();
    }
  });

  it("turns typed angles into rules", () => {
    for (const [angle, kind] of [[0, "level"], [90, "upright"], [-90, "upright"], [180, "level"], [30, "angle"], [-120, "angle"]] as const) {
      const d = blank(), [id] = draw(d, "line", [[5, 5], [9, 9]], { length: 20, angle }), line = d.curves[id] as Arc;
      expect(Object.values(d.rules).map((rule) => rule.kind)).toEqual(["distance", kind]);
      expect(d.points[line.b].x - 5).toBeCloseTo(20 * Math.cos((angle * PI) / 180), 6);
      expect(d.points[line.b].y - 5).toBeCloseTo(20 * Math.sin((angle * PI) / 180), 6);
      expect(loose(d)).toBe(2);
    }
  });
});

describe("snapping", () => {
  const d = blank(), lines = draw(d, "rectangle", [[10, 10], [50, 30]]);
  it("finds points, middles, curves, axes and the grid, in that order", () => {
    expect(snap(d, { x: 10.4, y: 9.8 }, 1, 1)).toMatchObject({ at: { x: 10, y: 10 }, word: "Point" });
    expect(snap(d, { x: 30.4, y: 10.3 }, 1, 1)).toMatchObject({ at: { x: 30, y: 10 }, rules: [{ kind: "middle", to: lines[0] }] });
    expect(snap(d, { x: 24.4, y: 10.3 }, 1, 1)).toMatchObject({ at: { x: 24, y: 10 }, rules: [{ kind: "on", to: lines[0] }] });
    expect(snap(d, { x: 0.3, y: 19.4 }, 1, 1)).toMatchObject({ at: { x: 0, y: 19 }, rules: [{ kind: "on", to: "ay" }] });
    expect(snap(d, { x: 0.3, y: -0.3 }, 1, 1).point).toBe("o");
    expect(snap(d, { x: 71.4, y: 41.6 }, 0.3, 1)).toMatchObject({ at: { x: 71, y: 42 }, rules: [] });
    expect(snap(d, { x: 71.4, y: 41.6 }, 0.3, 0)).toMatchObject({ at: { x: 71.4, y: 41.6 } });
  });
  it("keeps a line level, and in line with a point further on", () => {
    const from = { start: { x: 60, y: 40 }, startId: "x" };
    expect(snap(d, { x: 80.3, y: 40.4 }, 1, 1, from)).toMatchObject({ at: { x: 80, y: 40 }, rules: [{ kind: "level", line: true }], word: "Level" });
    expect(snap(d, { x: 50.4, y: 40.4 }, 1, 1, from)).toMatchObject({ at: { x: 50, y: 40 } });
    expect(snap(d, { x: 60.3, y: 0.4 }, 1, 1, from)).toMatchObject({ at: { x: 60, y: 0 }, rules: [{ kind: "on", to: "ax" }, { kind: "upright", line: true }] });
  });
});

describe("changing", () => {
  it("rounds corners and keeps the width measured from corner to corner", () => {
    let d = blank();
    draw(d, "rectangle", [{ ...at(0, 0), point: "o" }, [30, 20]], { width: 60, height: 40 });
    const corners = Object.keys(d.points).filter((id) => /^p/.test(id));
    for (const id of corners) d = got(round(d, id, 5));
    expect(area(d)).toBeCloseTo(2400 - (3 * (4 - PI) * 25) / 4, 6);
    expect(loose(d)).toBe(0);
    const [wide] = Object.entries(d.rules).find(([, rule]) => rule.kind === "distance" && rule.value === 60)!;
    d = withValue(d, wide, 80)!;
    expect(area(d)).toBeCloseTo(3200 - (3 * (4 - PI) * 25) / 4, 6);
    expect(why(round(d, "o", 50))).toMatch(/only room for a radius of/);
  });

  it("trims a line between two crossings, and a circle to an arc", () => {
    let d = blank();
    const lines = draw(d, "rectangle", [[0, 0], [60, 40]]), [ring] = draw(d, "circle", [[60, 20], [70, 20]]);
    d = got(trim(d, lines[1], { x: 60, y: 20 }));
    d = got(trim(d, ring, { x: 50, y: 20 }));
    expect(area(d)).toBeCloseTo(2400 + 50 * PI, 5);
    expect(outline(d).regions).toHaveLength(1);
    expect(outline(d).ends).toHaveLength(0);
    d = got(trim(d, ring, { x: 70, y: 20 }));
    expect(d.curves[ring]).toBeUndefined();
    expect(outline(d).gap?.size).toBeCloseTo(20, 5);
  });

  it("extends a line to the next curve, and refuses an end that is joined", () => {
    let d = blank();
    const lines = draw(d, "rectangle", [[0, 0], [60, 40]]), [short] = draw(d, "line", [[20, 5], [20, 30]]);
    d = got(extend(d, short, { x: 20, y: 28 }));
    d = got(extend(d, short, { x: 20, y: 6 }));
    expect(outline(d).regions.map((region) => +region.area.toFixed(6)).sort()).toEqual([1600, 800]);
    expect(why(extend(d, lines[0], { x: 60, y: 0 }))).toMatch(/joined/);
  });

  it("repeats a slot at a distance that is one size", () => {
    let d = blank();
    const made = draw(d, "slot", [[0, 0], [30, 0], [15, 5]], { length: 30, width: 10 }), before = loose(d);
    const change = offset(d, made[0], { x: 15, y: -9 }, 3);
    d = got(change);
    expect(loose(d)).toBe(before);
    expect(area(d)).toBeCloseTo(30 * 16 + 64 * PI - 30 * 10 - 25 * PI, 5);
    const [size] = Object.entries(d.rules).find(([, rule]) => rule.kind === "gap" && !rule.same)!;
    d = withValue(d, size, 5)!;
    expect(area(d)).toBeCloseTo(30 * 20 + 100 * PI - 30 * 10 - 25 * PI, 5);
    expect(why(offset(d, made[0], { x: 15, y: 0 }, 6))).toBeTruthy();
  });

  it("offsets a rectangle in both directions", () => {
    const d = blank(), lines = draw(d, "rectangle", [[0, 0], [60, 40]]);
    expect(area(got(offset(d, lines[2], { x: 30, y: 39 }, 4)))).toBeCloseTo(2400 - 52 * 32, 6);
    expect(area(got(offset(d, lines[2], { x: 30, y: 41 }, 4)))).toBeCloseTo(68 * 48 - 2400, 6);
    expect(why(offset(d, lines[2], { x: 30, y: 39 }, 25))).toBeTruthy();
  });

  it("mirrors half an outline into a whole one that stays the same on both sides", () => {
    let d = blank();
    const p = [[0, 0], [30, 0], [20, 25], [0, 25]] as Array<[number, number]>;
    const made: string[] = [];
    for (let i = 0; i < 3; i += 1) made.push(...draw(d, "line", [i ? { ...at(...p[i]), point: under(d, { x: p[i][0], y: p[i][1] }, 0.1)! } : { ...at(...p[0]), point: "o" }, i === 2 ? { ...at(...p[3]), rules: [{ kind: "on", to: "ay" }] } : p[i + 1]]));
    d = got(mirror(d, made, "ay"));
    expect(area(d)).toBeCloseTo(2 * 625, 6);
    const corner = under(d, { x: 30, y: 0 }, 0.1)!;
    d.points[corner].x = 40;
    expect(solve(d, [corner])).toBe(true);
    expect(area(d)).toBeCloseTo(2 * ((40 + 20) / 2) * 25, 1);
    expect(why(mirror(d, [], "ay"))).toMatch(/Pick/);
  });

  it("closes a small gap by joining and a wide one with a line", () => {
    for (const [last, lines] of [[[0.3, 0.4], 4], [[0, 12], 5]] as Array<[[number, number], number]>) {
      const d = blank(), p = [[0, 0], [40, 0], [40, 30], [0, 30], last] as Array<[number, number]>;
      for (let i = 0; i < 4; i += 1) draw(d, "line", [i ? { ...at(...p[i]), point: under(d, { x: p[i][0], y: p[i][1] }, 0.1)! } : p[0], p[i + 1]]);
      const { gap } = outline(d), closed = got(close(d, gap!.a, gap!.b));
      expect(outline(closed).loops).toHaveLength(1);
      expect(Object.values(closed.curves).filter((curve) => !curve.fixed)).toHaveLength(lines);
    }
  });

  it("offers only what fits the picks, and takes joined points apart and together again", () => {
    const d = blank(), lines = draw(d, "rectangle", [[5, 5], [60, 40]]), [ring] = draw(d, "circle", [[20, 20], [25, 20]]);
    expect(offers(d, [lines[0]]).map((offer) => offer.label)).toEqual(["Upright"]);
    expect(offers(d, [lines[0], ring]).map((offer) => offer.label)).toEqual(["Touching"]);
    expect(withRule(d, offers(d, [lines[0]])[0].rule!)).toMatchObject({ ok: false });
    const point = (d.curves[lines[0]] as Arc).b, apartNow = got(release(d, point));
    const free = (apartNow.curves[lines[1]] as Arc).a;
    apartNow.points[free].y += 6;
    expect(solve(apartNow, [free])).toBe(true);
    expect(outline(apartNow).loops).toHaveLength(1); // the circle is all that is closed now
    expect(Object.keys(apartNow.points)).toHaveLength(Object.keys(d.points).length + 1);
    const again = outline(apartNow).ends.map((end) => end.id);
    expect(outline(got(weld(apartNow, again[0], again[1]))).loops).toHaveLength(2);
  });

  it("measures two points across, upwards or straight, by where the size is put", () => {
    const d = blank(), [ring] = draw(d, "circle", [[20, 30], [25, 30]]);
    expect(sizeOf(d, ["o", ring], { x: 10, y: 50 })).toMatchObject({ kind: "across", value: 20 });
    expect(sizeOf(d, ["o", ring], { x: 40, y: 10 })).toMatchObject({ kind: "up", value: 30 });
    expect(sizeOf(d, ["o", ring], { x: 10, y: 15 })).toMatchObject({ kind: "distance", value: Math.hypot(20, 30) });
    expect(sizeOf(d, [ring])).toMatchObject({ kind: "diameter", value: 10 });
  });

  it("adds the missing sizes of anything", () => {
    for (const [tool, clicks] of [["rectangle", [[4, 5], [33, 27]]], ["slot", [[4, 5], [33, 27], [12, 20]]], ["polygon", [[4, 5], [9, 11]]], ["arc", [[4, 5], [30, 7], [12, 20]]], ["circle", [[4, 0], [9, 11]]]] as Array<[DrawId, Array<[number, number]>]>) {
      const d = blank();
      draw(d, tool, clicks);
      const full = missing(d, loose);
      expect(loose(full), tool).toBe(0);
      expect(Math.abs(area(full) - area(d)), tool).toBeLessThan(1); // sizes come out in whole hundredths
    }
  });
});

describe("keeping", () => {
  it("reads an outline back with its rules, and keeps a drawing small", () => {
    const d = blank();
    draw(d, "rectangle", [[0, 0], [60, 40]]); draw(d, "slot", [[20, 20], [40, 20], [30, 24]]); draw(d, "circle", [[50, 30], [53, 30]]);
    const profiles = outline(d).loops.map(toProfile), back = fromProfiles(blank(), profiles);
    expect(area(back)).toBeCloseTo(area(d), 5);
    expect(Object.values(back.curves).filter((curve) => curve.kind === "circle")).toHaveLength(1);
    expect(loose(back)).toBe(4 + 4 + 3);
    const kept = lean(d), edge = blank();
    expect(Object.keys(kept.points)).toHaveLength(Object.keys(d.points).length);
    expect(Object.keys(lean(edge).curves)).toEqual(["ax", "ay"]);
  });
});

describe("a shape by numbers, as a phone draws it", () => {
  /** A face of 80 x 50 with its middle in the middle of the sheet. */
  const face = () => { const d = blank(), ring = [[-40, -25], [40, -25], [40, 25], [-40, 25]].map(([x, y]) => { const id = addPoint(d, { x, y }); d.points[id].fixed = true; return id; }); ring.forEach((a, i) => addCurve(d, { kind: "line", a, b: ring[(i + 1) % 4], fixed: true })); return d; };
  it("lies where it was put, with every size set and every size kept in the drawing", () => {
    const { PI } = Math, sizes: Record<Shape, [Laid["sizes"], number]> = { rectangle: [{ width: 12, height: 8 }, 96], circle: [{ diameter: 5 }, 6.25 * PI], slot: [{ length: 15, width: 5, angle: 0 }, 75 + 6.25 * PI], polygon: [{ width: 10 }, 50 * Math.sqrt(3)], line: [{ length: 20, angle: 90 }, 0] };
    for (const base of [face(), blank()]) for (const kind of Object.keys(sizes) as Shape[]) {
      const corner = cornerOf(base), d = withShape(base, { kind, sizes: sizes[kind][0], sides: 6, x: 10, y: 12.5 })!;
      expect(d, kind).not.toBeNull();
      expect(area(d), kind).toBeCloseTo(sizes[kind][1], 4);
      expect(loose(d), kind).toBe(0);
      const middle = { x: corner.x + 10, y: corner.y + 12.5 };
      expect(Object.entries(d.points).some(([id, point]) => !base.points[id] && apart(point, middle) < 1e-6), `${kind} has its middle there`).toBe(true);
    }
  });
  it("makes a plate with four holes and a slot, and the next one stands beside the last", () => {
    let d = face();
    for (const [x, y] of [[8, 8], [72, 8], [72, 42], [8, 42]]) d = withShape(d, { kind: "circle", sizes: { diameter: 5 }, sides: 6, x, y })!;
    d = withShape(d, { kind: "slot", sizes: { length: 20, width: 6, angle: 30 }, sides: 6, x: 40, y: 25 })!;
    expect(outline(d).loops.length).toBe(5);
    expect(area(d)).toBeCloseTo(4 * 6.25 * Math.PI + 120 + 9 * Math.PI, 3);
    const one = begun(d, "circle"), next = beside(one);
    expect([one.x, one.y]).toEqual([40, 25]);
    expect(next.x).toBe(50);
    expect(withShape(d, { ...one, sizes: { diameter: 0 } })).toBeNull();
  });
});
