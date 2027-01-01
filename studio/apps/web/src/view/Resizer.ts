// Corner handles on a plain shape. Pulling one shows the new size at once and, on release, changes the numbers of
// the feature itself. The opposite corner stays where it is.

import { FINGER } from "@/ui/small";
import * as THREE from "three";
import type { Feature, Vec3 } from "@/doc/types";
import type { BodyView } from "./BodyView";
import { canResize, resizeArgs, sizeOf, withSize } from "./resize";
import type { Stage } from "./Stage";

type Handle = { at: THREE.Vector3; keep: Vec3; axes: Array<0 | 1 | 2> };
type Options = {
  grid: () => number;
  /** Points on screen where the arrows are. */
  arrows: () => Array<{ x: number; y: number }>;
  /** Told when a handle here has the pointer, and when it no longer has it. */
  hold: (held: boolean) => void;
  /** While pulling, with the size so far; null when it is over. */
  show: (size: Vec3 | null) => void;
  commit: (body: string, args: ReturnType<typeof resizeArgs>) => void;
};
const REACH = 11 * FINGER;

/** A square with a dark rim, so that it shows on a light workplane too. */
function square() {
  const n = 12, data = new Uint8Array(n * n * 4);
  for (let i = 0; i < n * n; i += 1) { const x = i % n, y = Math.floor(i / n), rim = x === 0 || y === 0 || x === n - 1 || y === n - 1; data.set(rim ? [40, 46, 56, 255] : [255, 255, 255, 255], i * 4); }
  const map = new THREE.DataTexture(data, n, n);
  map.needsUpdate = true;
  return map;
}

export class Resizer {
  private dots = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ size: 12, map: square(), sizeAttenuation: false, depthTest: false, transparent: true, vertexColors: true }));
  private view: BodyView | null = null;
  private feature: Feature | null = null;
  private handles: Handle[] = [];
  private hot = -1;
  private seen = "";
  private stopFrame: () => void;
  private stopDrag: (() => void) | null = null;

  constructor(private stage: Stage, private options: Options) {
    this.dots.renderOrder = 9;
    this.dots.matrixAutoUpdate = false;
    this.dots.frustumCulled = false;
    this.dots.visible = false;
    const ratio = stage.renderer.getPixelRatio();
    (this.dots.material as THREE.PointsMaterial).size = 12 * ratio;
    stage.helpers.add(this.dots);
    this.stopFrame = stage.onFrame(() => { if (!this.stopDrag) this.place(); });
  }

  dispose() {
    this.stopDrag?.();
    this.stopFrame();
    this.stage.helpers.remove(this.dots);
  }

  attach(view: BodyView | null) {
    if (this.stopDrag) return;
    const feature = view?.body.kind === "features" && view.body.features?.length === 1 && !view.body.locked ? view.body.features[0] : null;
    this.view = view;
    this.feature = feature && canResize(feature) ? feature : null;
    this.dots.visible = Boolean(this.feature);
    this.heat(-1);
    if (this.feature && view) {
      this.dots.matrix.copy(view.group.matrix);
      this.dots.matrixWorldNeedsUpdate = true;
      this.seen = "";
      this.place();
    }
    this.stage.invalidate();
  }

  set hidden(hidden: boolean) {
    this.dots.visible = Boolean(this.feature) && !hidden;
  }

  /** The corners on this side of the shape, and one handle for the height on the rim, in sight and where the arrows leave most room. */
  private place() {
    const { view, stage } = this;
    if (!this.feature || !view) return;
    const { min, max } = view.localBox;
    const eye = stage.camera.position.clone().applyMatrix4(view.group.matrix.clone().invert());
    const toward = { x: [eye.x < min.x, eye.x > max.x], y: [eye.y < min.y, eye.y > max.y] }, above = eye.z > max.z, below = eye.z < min.z;
    const corners = ([[0, 0], [1, 0], [1, 1], [0, 1]] as const).filter(([x, y]) => below || toward.x[x] || toward.y[y]);
    const rim = ([[0, 0.5], [1, 0.5], [0.5, 0], [0.5, 1]] as const).filter(([x, y]) => above || (x !== 0.5 ? toward.x[x] : toward.y[y as 0 | 1]))
      .map(([x, y]) => new THREE.Vector3(min.x + (max.x - min.x) * x, min.y + (max.y - min.y) * y, max.z));
    const arrows = this.options.arrows(), { clientWidth: wide, clientHeight: high } = stage.host;
    const room = (at: THREE.Vector3) => { const on = stage.project(at.clone().applyMatrix4(view.group.matrix)); return on.x < REACH || on.y < REACH || on.x > wide - REACH || on.y > high - REACH ? -1 : Math.min(...arrows.map((arrow) => Math.hypot(arrow.x - on.x, arrow.y - on.y))); };
    const top = rim.map((at) => ({ at, room: room(at) })).sort((a, b) => b.room - a.room)[0]?.at;
    const seen = JSON.stringify([corners, top?.toArray(), min, max]);
    if (seen === this.seen) return;
    this.seen = seen;
    this.heat(-1);
    this.handles = corners.map(([x, y]): Handle => ({ at: new THREE.Vector3(x ? max.x : min.x, y ? max.y : min.y, min.z), keep: [1 - x, 1 - y, 0], axes: [0, 1] }));
    if (top) this.handles.push({ at: top, keep: [0.5, 0.5, 0], axes: [2] });
    this.paint();
  }

  private paint() {
    const colors = this.handles.flatMap((_, i) => (i === this.hot ? [1, 0.55, 0.05] : [1, 1, 1]));
    this.dots.geometry.dispose();
    this.dots.geometry = new THREE.BufferGeometry().setFromPoints(this.handles.map((handle) => handle.at));
    this.dots.geometry.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
    this.stage.invalidate();
  }

  private heat(hot: number) {
    if (hot >= 0 !== this.hot >= 0) this.options.hold(hot >= 0);
    this.hot = hot;
  }

  /** Where its handles are on screen. */
  get spots() { return this.dots.visible ? this.handles.map(({ at }) => this.stage.project(at.clone().applyMatrix4(this.dots.matrix))).filter(({ behind }) => !behind) : []; }

  /** The handle under the pointer. Lights it and says whether there is one. */
  hover(clientX: number, clientY: number) {
    if (this.stopDrag) return true;
    let hot = -1;
    if (this.feature) {
      const rect = this.stage.host.getBoundingClientRect();
      let reach = REACH;
      this.handles.forEach((handle, i) => {
        const at = this.stage.project(handle.at.clone().applyMatrix4(this.dots.matrix)), away = Math.hypot(at.x + rect.left - clientX, at.y + rect.top - clientY);
        if (!at.behind && away < reach) { reach = away; hot = i; }
      });
    }
    if (hot !== this.hot) { this.heat(hot); this.paint(); }
    return hot >= 0;
  }

  /** Take the handle under the press, when there is one. */
  grab(event: PointerEvent) {
    this.hover(event.clientX, event.clientY);
    const { view, feature, stage } = this, handle = this.handles[this.hot];
    if (!view || !feature || !handle) return false;
    const base = view.group.matrix.clone(), inverse = base.clone().invert();
    const low = view.localBox.min.toArray() as Vec3, high = view.localBox.max.toArray() as Vec3;
    const fixed = new THREE.Vector3(...low.map((value, i) => value + (high[i] - value) * handle.keep[i]));
    const old = sizeOf(feature);
    let size = old;
    const local = (pointer: PointerEvent) => stage.ray(pointer.clientX, pointer.clientY).ray.clone().applyMatrix4(inverse);
    const at = (pointer: PointerEvent): THREE.Vector3 | null => {
      const ray = local(pointer);
      if (handle.axes.length === 2) return ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), -handle.at.z), new THREE.Vector3());
      const nearest = new THREE.Vector3();
      ray.distanceSqToSegment(handle.at.clone().setZ(handle.at.z - 1e4), handle.at.clone().setZ(handle.at.z + 1e4), undefined, nearest);
      return nearest;
    };
    const start = at(event);
    if (!start) return false;
    stage.controls.enabled = false;
    const slack = handle.at.clone().sub(start);
    const move = (pointer: PointerEvent) => {
      const point = at(pointer)?.add(slack);
      if (!point) return;
      const grid = pointer.altKey ? 0 : this.options.grid() * (pointer.shiftKey ? 0.1 : 1);
      const reachTo = (axis: 0 | 1 | 2) => {
        const drawn = (point.getComponent(axis) - fixed.getComponent(axis)) * (handle.at.getComponent(axis) >= fixed.getComponent(axis) ? 1 : -1);
        const scaled = drawn * (old[axis] / (high[axis] - low[axis])) ; // the box of the mesh is a hair smaller on round shapes
        return Math.max(grid || 0.1, Math.round((grid ? Math.round(scaled / grid) * grid : scaled) * 1e4) / 1e4);
      };
      const first = handle.axes[0], longer = handle.axes.length === 2 && reachTo(1) / old[1] > reachTo(0) / old[0] ? 1 : first;
      let next = withSize(feature, longer, reachTo(longer));
      for (const axis of handle.axes) if (withSize({ ...feature }, axis, next[axis]).every((value, i) => i === axis || value === old[i])) next = Object.assign([...next], { [axis]: reachTo(axis) }) as Vec3;
      size = next;
      const k = size.map((value, i) => value / old[i]);
      view.group.matrix.copy(base).multiply(new THREE.Matrix4().makeTranslation(fixed)).multiply(new THREE.Matrix4().makeScale(k[0], k[1], k[2])).multiply(new THREE.Matrix4().makeTranslation(fixed.clone().negate()));
      view.group.matrixWorldNeedsUpdate = true;
      this.dots.matrix.copy(view.group.matrix);
      this.dots.matrixWorldNeedsUpdate = true;
      this.options.show(size);
      stage.invalidate();
    };
    const end = (keep: boolean) => {
      this.stopDrag?.();
      this.options.show(null);
      if (keep && size.some((value, i) => Math.abs(value - old[i]) > 1e-9)) return this.options.commit(view.id, resizeArgs(feature, size, handle.keep, low, high));
      view.group.matrix.copy(base);
      view.group.matrixWorldNeedsUpdate = true;
      this.attach(view);
    };
    const up = () => end(true), key = (pressed: KeyboardEvent) => { if (pressed.key === "Escape") { pressed.stopImmediatePropagation(); end(false); } };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("keydown", key, true);
    this.stopDrag = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("keydown", key, true);
      this.stopDrag = null;
      stage.controls.enabled = true;
    };
    return true;
  }
}
