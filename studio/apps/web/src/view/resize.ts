// The sizes of a plain shape, and how to change them without stretching the result: a new width of a cylinder is a
// new radius in its feature. Everything here is in the body's own frame.

import type { Feature, Vec3 } from "@/doc/types";
import { placement } from "./BodyView";

type Sizes = { of: (p: Params) => Vec3; to: (size: Vec3, p: Params) => Params; tied: "none" | "xy" | "all" };
type Params = Record<string, unknown>;
const n = (p: Params, key: string, fallback: number) => (typeof p[key] === "number" ? (p[key] as number) : fallback);
const box = (fallback: Vec3): Sizes => ({ of: (p) => (Array.isArray(p.size) ? ([...p.size] as Vec3) : fallback), to: (size) => ({ size }), tied: "none" });

const SHAPES: Record<string, Sizes> = {
  box: box([10, 10, 10]),
  rounded_box: box([20, 20, 10]),
  wedge: box([20, 20, 12]),
  pyramid: box([20, 20, 20]),
  cylinder: { of: (p) => [2 * n(p, "radius", 5), 2 * n(p, "radius", 5), n(p, "height", 10)], to: ([x, , z]) => ({ radius: x / 2, height: z }), tied: "xy" },
  sphere: { of: (p) => [2 * n(p, "radius", 5), 2 * n(p, "radius", 5), 2 * n(p, "radius", 5)], to: ([x]) => ({ radius: x / 2 }), tied: "all" },
  half_sphere: { of: (p) => [2 * n(p, "radius", 10), 2 * n(p, "radius", 10), n(p, "radius", 10)], to: ([x]) => ({ radius: x / 2 }), tied: "all" },
  cone: {
    of: (p) => { const r = Math.max(n(p, "radius1", 5), n(p, "radius2", 0)); return [2 * r, 2 * r, n(p, "height", 10)]; },
    to: ([x, , z], p) => { const old = Math.max(n(p, "radius1", 5), n(p, "radius2", 0)), k = x / 2 / old; return { radius1: tidy(n(p, "radius1", 5) * k), radius2: tidy(n(p, "radius2", 0) * k), height: z }; },
    tied: "xy",
  },
  tube: {
    // The wall keeps its thickness.
    of: (p) => [2 * n(p, "outer_r", 8), 2 * n(p, "outer_r", 8), n(p, "height", 10)],
    to: ([x, , z], p) => ({ outer_r: x / 2, inner_r: tidy(Math.max(0.1, x / 2 - (n(p, "outer_r", 8) - n(p, "inner_r", 5)))), height: z }),
    tied: "xy",
  },
  torus: {
    of: (p) => { const r = n(p, "major_r", 10) + n(p, "minor_r", 3); return [2 * r, 2 * r, 2 * n(p, "minor_r", 3)]; },
    to: ([x, , z]) => ({ major_r: tidy(Math.max(x / 2 - z / 2, z / 2 + 0.1)), minor_r: z / 2 }),
    tied: "xy",
  },
  slot: { of: (p) => [n(p, "length", 24), n(p, "width", 10), n(p, "height", 8)], to: ([x, y, z]) => ({ length: Math.max(x, y + 0.1), width: y, height: z }), tied: "none" },
};

const tidy = (value: number) => Math.round(value * 1e6) / 1e6;

export const canResize = (feature: Feature | undefined) => Boolean(feature && SHAPES[feature.type] && !turned(feature));
const turned = (feature: Feature) => { const rot = feature.transform?.rot; return Boolean(rot && Object.values(rot).some((value) => typeof value === "number" && Math.abs(value) > 1e-9)); };
export const sizeOf = (feature: Feature): Vec3 => SHAPES[feature.type].of(feature.params);

export const paramsFor = (feature: Feature, size: Vec3): Params => SHAPES[feature.type].to(size, feature.params);

/** What the size becomes when one direction is set: a cylinder's width and depth go together. */
export function withSize(feature: Feature, axis: 0 | 1 | 2, value: number): Vec3 {
  const { tied } = SHAPES[feature.type], old = sizeOf(feature), next = [...old] as Vec3;
  if (tied === "all") { const k = value / old[axis]; return next.map((v) => tidy(v * k)) as Vec3; }
  next[axis] = value;
  if (tied === "xy" && axis < 2) { next[0] = value; next[1] = value; }
  return next;
}

/**
 * The change that gives a feature a new size while one point of it stays: `keep` is 0, 0.5 or 1 per direction, from
 * the low side to the high side of the shape's own box (`low` and `high`, before the change).
 */
export function resizeArgs(feature: Feature, size: Vec3, keep: Vec3, low: Vec3, high: Vec3) {
  const shape = SHAPES[feature.type], params = shape.to(size, feature.params), old = shape.of(feature.params);
  const now = shape.of({ ...feature.params, ...params });
  const origin = (feature.transform?.pos ?? [0, 0, 0]) as Vec3, centre = (feature.params.center as Vec3 | undefined) ?? [0, 0, 0];
  const pos = origin.map((at, i) => {
    const base = at + centre[i], k = now[i] / old[i];
    const before = low[i] + (high[i] - low[i]) * keep[i];
    const after = base + (before - base) * k;
    return tidy(at + before - after);
  }) as Vec3;
  return { id: feature.id, params, transform: { pos } };
}

/** Shapes that stand around their own origin, so that the box around one is known from its numbers. */
const MIDDLED = new Set(["box", "rounded_box", "cylinder", "cone", "tube", "sphere", "torus", "slot"]);
export function ownBox(feature: Feature): { low: Vec3; high: Vec3 } | null {
  if (!canResize(feature) || !MIDDLED.has(feature.type)) return null;
  const size = sizeOf(feature), pos = (feature.transform?.pos ?? [0, 0, 0]) as Vec3, centre = (feature.params.center as Vec3 | undefined) ?? [0, 0, 0];
  const side = (by: number) => pos.map((at, i) => at + centre[i] + by * size[i]) as Vec3;
  return { low: side(-0.5), high: side(0.5) };
}

/** New numbers for the first shape of a body, whose base stays on the bed instead of sinking into it. */
export function standing(feature: Feature, params: Params): Feature["transform"] | undefined {
  const old = ownBox(feature), next = ownBox({ ...feature, params });
  if (!old || !next || Math.abs(old.low[2] - next.low[2]) < 1e-9) return undefined;
  const pos = (feature.transform?.pos ?? [0, 0, 0]) as Vec3;
  return { pos: [pos[0], pos[1], tidy(pos[2] + old.low[2] - next.low[2])] };
}

export const directionOf = (feature: Feature) => {
  const rot = feature.transform?.rot, turn = Array.isArray(rot) ? rot : [rot?.x ?? 0, rot?.y ?? 0, rot?.z ?? 0];
  return placement({ pos: (feature.transform?.pos ?? [0, 0, 0]) as Vec3, rot: turn as Vec3 });
};
