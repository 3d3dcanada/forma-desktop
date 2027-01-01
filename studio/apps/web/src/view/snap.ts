// Snapping while something is dragged: faces flush, centres in line, edges touching, then the grid.
// Every one of those is two things sharing a coordinate, so a body is a list of coordinates along each axis.

import * as THREE from "three";
import type { BodyView } from "./BodyView";

export type AxisIndex = 0 | 1 | 2;
export type Mark = { value: number; at: THREE.Vector3; what: "face" | "centre" };
export type Marks = [Mark[], Mark[], Mark[]];
export type Guide = { from: THREE.Vector3; to: THREE.Vector3; what: Mark["what"] };

/** The coordinates worth snapping to: the ends and middle of the body, its flat faces and its round axes. */
export function marksOf(view: BodyView, matrix = view.group.matrix): Marks {
  const box = view.localBox.clone().applyMatrix4(matrix), centre = box.getCenter(new THREE.Vector3());
  const marks: Marks = [[], [], []];
  const push = (axis: AxisIndex, value: number, at: THREE.Vector3, what: Mark["what"]) => {
    if (marks[axis].some((mark) => Math.abs(mark.value - value) < 1e-7)) return;
    marks[axis].push({ value, at: at.clone().setComponent(axis, value), what });
  };
  const normal = new THREE.Vector3(), point = new THREE.Vector3();
  // Exact numbers from the service go first; the box comes from the mesh, which is rounded to 32 bits.
  for (const face of view.entry.faces) {
    if (face.surfaceType === "plane" && face.normal) {
      normal.set(...face.normal).transformDirection(matrix);
      const axis = [0, 1, 2].find((i) => Math.abs(normal.getComponent(i)) > 1 - 1e-9) as AxisIndex | undefined;
      if (axis !== undefined) push(axis, clean(point.set(...face.center).applyMatrix4(matrix).getComponent(axis)), point, "face");
    } else if (face.axis) {
      normal.set(...face.axis.dir).transformDirection(matrix);
      point.set(...face.axis.origin).applyMatrix4(matrix);
      for (const axis of [0, 1, 2] as const) if (Math.abs(normal.getComponent(axis)) < 1e-6) push(axis, clean(point.getComponent(axis)), point, "centre");
    }
  }
  for (const axis of [0, 1, 2] as const) {
    const near = (value: number) => marks[axis].some((mark) => Math.abs(mark.value - value) < 1e-3);
    for (const end of [box.min, box.max]) if (!near(end.getComponent(axis))) push(axis, clean(end.getComponent(axis)), centre, "face");
    if (!near(centre.getComponent(axis))) push(axis, clean(centre.getComponent(axis)), centre, "centre");
  }
  return marks;
}

const clean = (value: number) => Math.round(value * 1e6) / 1e6;

/**
 * Move `offset` so that a mark of the moving body meets a mark of another one, when one is within `reach`.
 * Along axes where nothing is near, `anchor` lands on the grid. `axes` are the directions that may move.
 */
export function snapOffset(offset: THREE.Vector3, axes: AxisIndex[], moving: Marks, others: Marks[], options: { reach: number; grid: number; anchor: THREE.Vector3 }) {
  const out = offset.clone(), guides: Array<{ axis: AxisIndex; mine: Mark; other: Mark }> = [];
  for (const axis of axes) {
    const raw = offset.getComponent(axis);
    let best: { shift: number; mine: Mark; other: Mark } | null = null;
    for (const marks of others) for (const other of marks[axis]) for (const mine of moving[axis]) {
      if (mine.what !== other.what) continue; // a middle on a face says nothing
      const shift = other.value - (mine.value + raw);
      if (Math.abs(shift) <= options.reach && (!best || Math.abs(shift) < Math.abs(best.shift) - 1e-9)) best = { shift, mine, other };
    }
    if (best) {
      out.setComponent(axis, clean(best.other.value - best.mine.value));
      guides.push({ axis, mine: best.mine, other: best.other });
    } else if (options.grid > 0) {
      const anchor = options.anchor.getComponent(axis);
      out.setComponent(axis, clean(Math.round((anchor + raw) / options.grid) * options.grid - anchor));
    }
  }
  return { offset: out, guides: guides.map(({ axis, mine, other }): Guide => ({ from: mine.at.clone().add(out).setComponent(axis, other.value), to: other.at.clone(), what: other.what })) };
}

/** A place for a new body: the middle when it is free, else the closest free spot around what is there. */
export function freeSpot(boxes: THREE.Box3[], size: THREE.Vector3, gap = 8): [number, number] {
  const free = (x: number, y: number) => boxes.every((box) => x - size.x / 2 >= box.max.x + gap - 1e-6 || x + size.x / 2 <= box.min.x - gap + 1e-6 || y - size.y / 2 >= box.max.y + gap - 1e-6 || y + size.y / 2 <= box.min.y - gap + 1e-6);
  if (free(0, 0)) return [0, 0];
  const spots: Array<[number, number]> = [];
  for (const box of boxes) {
    const middle = box.getCenter(new THREE.Vector3());
    const up = Math.ceil(box.max.y + gap + size.y / 2), down = Math.floor(box.min.y - gap - size.y / 2), right = Math.ceil(box.max.x + gap + size.x / 2), left = Math.floor(box.min.x - gap - size.x / 2);
    for (const y of [Math.round(middle.y), 0, up, down]) spots.push([right, y], [left, y]);
    for (const x of [Math.round(middle.x), 0, right, left]) spots.push([x, up], [x, down]);
  }
  const found = spots.filter(([x, y]) => free(x, y)).sort((a, b) => Math.hypot(...a) - Math.hypot(...b) || b[0] - a[0] || a[1] - b[1])[0];
  return found ?? [Math.ceil(Math.max(...boxes.map((box) => box.max.x)) + gap + size.x / 2), 0];
}
