import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { explode } from "@/view/explode";

const box = (low: number[], high: number[]) => new THREE.Box3(new THREE.Vector3(...low), new THREE.Vector3(...high));
/** The boxes pulled apart, and the names in their order along an axis. */
function apart(parts: Record<string, THREE.Box3>, axis: "x" | "z") {
  const names = Object.keys(parts), moves = explode(Object.values(parts)), now = names.map((name, i) => ({ name, box: parts[name].clone().translate(moves[i]) }));
  now.forEach((one, i) => now.slice(i + 1).forEach((other) => expect(one.box.intersectsBox(other.box), `${one.name} and ${other.name}`).toBe(false)));
  return { now, order: [...now].sort((a, b) => a.box.min[axis] - b.box.min[axis]).map(({ name }) => name) };
}

describe("pulling bodies apart", () => {
  it("leaves pins between the pieces they hold together, side by side", () => {
    const pin = (x: number, y: number) => box([x - 8, y - 2, 8], [x + 8, y + 2, 12]);
    const { now, order } = apart({
      left: box([-150, -20, 0], [-50, 20, 20]), middle: box([-50, -20, 0], [60, 20, 20]), right: box([60, -20, 0], [150, 20, 20]),
      "pin a": pin(-50, -15), "pin b": pin(-50, 15), "pin c": pin(60, -15), "pin d": pin(60, 15),
    }, "x");
    expect(order).toEqual(["left", "pin a", "pin b", "middle", "pin c", "pin d", "right"]);
    expect(now[3].box.min.x).toBeCloseTo(now[4].box.min.x);
  });

  it("puts screws above the lid they go through, and what is inside below it", () => {
    const { order } = apart({
      screw: box([-3, -3, 12], [3, 3, 34]), lid: box([-30, -20, 30], [30, 20, 33]), box: box([-30, -20, 0], [30, 20, 30]), board: box([-20, -10, 16], [20, 10, 18]),
    }, "z");
    expect(order).toEqual(["box", "board", "lid", "screw"]);
  });
});
