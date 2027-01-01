// Where bodies go when they are pulled apart: each along the axis on which it comes out of the biggest one, and far
// enough that none is left inside or in front of another. What lies between two bodies stays between them.

import * as THREE from "three";

const ROOM = 0.18; // of the size of the whole, between two bodies
const AXES = ["x", "y", "z"] as const;

/** How far each box is moved when they are fully apart. The biggest box, or of several the one nearest to the middle, stays. */
export function explode(boxes: THREE.Box3[]): THREE.Vector3[] {
  const whole = boxes.reduce((sum, box) => sum.union(box), new THREE.Box3()), centre = whole.getCenter(new THREE.Vector3()), gap = whole.getSize(new THREE.Vector3()).length() * ROOM;
  const size = (box: THREE.Box3) => box.getSize(new THREE.Vector3()), off = (box: THREE.Box3) => box.getCenter(new THREE.Vector3()).sub(centre).length();
  const moves = boxes.map(() => new THREE.Vector3()), [first, ...others] = [...boxes].sort((a, b) => size(b).length() - size(a).length() || off(a) - off(b));
  const ways = others.map((box) => {
    const way = box.getCenter(new THREE.Vector3()).sub(first.getCenter(new THREE.Vector3())), sum = size(box).add(size(first)).multiplyScalar(0.5);
    // A pin, a screw or a lid leaves where it sticks out. Otherwise the shortest way out counts.
    const out = AXES.filter((axis) => box.max[axis] > first.max[axis] + 1e-3 || box.min[axis] < first.min[axis] - 1e-3);
    const axis = out.length === 1 ? out[0] : AXES.reduce((best, one) => (Math.abs(way[one]) - sum[one] >= Math.abs(way[best]) - sum[best] - 1e-6 ? one : best));
    const side = way[axis] < -1e-6 ? -1 : 1;
    return { box, axis, side, far: way[axis] * 0.35, reach: side > 0 ? box.max[axis] : -box.min[axis] };
  });
  // The one that reaches least goes first, so a pin stops before the piece it is stuck in, and a screw goes over the lid.
  const stand = [first];
  for (const { box, axis, side, far } of ways.sort((a, b) => a.reach - b.reach || size(b.box).length() - size(a.box).length())) {
    const move = moves[boxes.indexOf(box)];
    move[axis] = far;
    for (let again = true; again;) {
      again = false;
      const now = box.clone().translate(move);
      for (const other of stand) {
        const near = other.clone();
        near.min[axis] -= gap;
        near.max[axis] += gap;
        if (AXES.some((one) => near.max[one] <= now.min[one] + 1e-3 || near.min[one] >= now.max[one] - 1e-3)) continue;
        move[axis] += side * ((side > 0 ? near.max[axis] - now.min[axis] : now.max[axis] - near.min[axis]) + 2e-3);
        again = true;
        break;
      }
    }
    stand.push(box.clone().translate(move));
  }
  return moves;
}
