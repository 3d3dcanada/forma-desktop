// The ruler stands at a corner, and what is picked shows how far it is from there along the three ways of the workplane.
// A typed number moves it.

import * as THREE from "three";
import type { Feature, Vec3 } from "@/doc/types";
import type { Dim } from "@/view/Dims";
import { directionOf } from "@/view/resize";
import { round, studio } from "./studio";
import { formatLength, parseLength } from "./units";

const NAMES = ["left or right", "front or back", "up or down"], v = (at: readonly number[]) => new THREE.Vector3(...(at as Vec3));
/** What is measured to: from `low` to `high` as seen from the ruler, and what moves it along one of the three. */
type Thing = { low: THREE.Vector3; high: THREE.Vector3; move?: (by: THREE.Vector3) => unknown; /** The way it cannot go, in the world. */ stuck?: THREE.Vector3 };

/** The hole a round side belongs to. */
const holeAt = (features: Feature[] | null | undefined, origin: THREE.Vector3, along: THREE.Vector3) => features?.find((step) => {
  if (step.type !== "hole" || step.suppressed) return false;
  const place = directionOf(step), way = new THREE.Vector3(0, 0, 1).transformDirection(place), off = origin.clone().sub(new THREE.Vector3().setFromMatrixPosition(place));
  return Math.abs(way.dot(along)) > 0.9999 && off.addScaledVector(along, -off.dot(along)).length() < 1e-3;
});

function thing(back: THREE.Matrix4): Thing | null {
  const { selection, step } = studio.ui.get(), [pick] = selection, view = pick && studio.views.get(pick.body), body = pick && studio.session?.body(pick.body);
  if (!pick || !view || !body) return null;
  const { matrix } = view.group, bodies = studio.selectedBodies(), free = studio.session?.snapshot.past === null && !bodies.some((one) => one.locked);
  const moveAll = free ? (by: THREE.Vector3) => studio.shift(bodies, by) : undefined, point = (at: THREE.Vector3, more: Partial<Thing> = {}): Thing => { const seen = at.applyMatrix4(matrix).applyMatrix4(back); return { low: seen, high: seen, move: moveAll, ...more }; };
  const moveStep = (feature: Feature): Partial<Thing> => ({
    stuck: new THREE.Vector3(0, 0, 1).transformDirection(directionOf(feature)).transformDirection(matrix),
    move: free ? (by) => studio.updateFeature(body.id, feature.id, { transform: { pos: v(feature.transform?.pos ?? [0, 0, 0]).addScaledVector(by.clone().transformDirection(matrix.clone().invert()), by.length()).toArray().map((value) => round(value, 4)) as Vec3 } }, "Moved a hole") : undefined,
  });
  const feature = step ? studio.feature(body.id, step) : undefined;
  if (feature?.type === "hole" || feature?.type === "text") return point(new THREE.Vector3().setFromMatrixPosition(directionOf(feature)), moveStep(feature));
  if (selection.length === 1 && pick.kind !== "body") {
    if (pick.kind === "point") { const [id, end] = pick.id.split(":"), at = view.edge(id)?.[end as "start" | "end"]; return at ? point(v(at)) : null; }
    const part = pick.kind === "face" ? view.face(pick.id) : view.edge(pick.id);
    if (!part?.axis) return part ? point(v(part.center)) : null;
    const along = v(part.axis.dir).normalize(), base = v(part.axis.origin), hole = holeAt(body.features, base, along);
    return point(base.clone().addScaledVector(along, v(part.center).sub(base).dot(along)), hole && moveStep(hole));
  }
  const box = bodies.reduce((all, one) => { const own = studio.views.get(one.id); return own ? all.union(own.localBox.clone().applyMatrix4(back.clone().multiply(own.group.matrix))) : all; }, new THREE.Box3());
  return { low: box.min, high: box.max, move: moveAll };
}

/** The ruler's own three ways, from where it stands. */
export function rulerFrame() {
  const { ruler } = studio.ui.get();
  return ruler && studio.ground.setPosition(...ruler);
}

export function rulerDims(): Dim[] {
  const frame = rulerFrame(), what = frame && thing(frame.clone().invert());
  if (!frame || !what) return [];
  const ways = [0, 1, 2].map((axis) => new THREE.Vector3().setFromMatrixColumn(frame, axis));
  // To the side of it that looks at the ruler. Where the ruler stands beside it, that is its lower side.
  const far = ways.map((_, axis) => { const low = what.low.getComponent(axis), high = what.high.getComponent(axis); return high < -1e-6 ? high : low; });
  const at = [new THREE.Vector3().setFromMatrixPosition(frame)];
  far.forEach((value, axis) => at.push(at[axis].clone().addScaledVector(ways[axis], value)));
  return far.map((value, axis): Dim => {
    const other = what.high.getComponent(axis) < -1e-6 ? -1 : 1, held = what.stuck && Math.abs(what.stuck.dot(ways[axis])) > 1e-6;
    return {
      id: `ruler-${axis}`, name: `From the ruler, ${NAMES[axis]}`, from: at[axis], to: at[axis + 1], away: ways[axis === 2 ? 0 : 2], gap: 0, mark: true, text: formatLength(value * other),
      set: what.move && !held ? (typed) => {
        const wish = parseLength(typed);
        if (wish === null) return false;
        const by = wish * other - value;
        if (Math.abs(by) > 1e-9) void what.move!(ways[axis].clone().multiplyScalar(by));
        return true;
      } : undefined,
    };
  });
}
