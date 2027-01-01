// The handles that stand on the part and are pulled: an arrow for a length, a ring for an edge or a turn, a dot for a corner. Each
// sits on what it makes, so it stays under the hand.

import { FINGER } from "@/ui/small";
import * as THREE from "three";
import type { Stage } from "./Stage";

export type Pull = {
  /** Its name among several. The first of them is the one that the card stands beside. */
  key?: string;
  color?: string;
  at: THREE.Vector3; // where the length is nought
  way: THREE.Vector3; // unit direction in which it grows
  value: number;
  set: (value: number) => void;
  /** How many mm the handle goes along `way` for each mm of the length. 1 when it is left out. */
  reach?: number;
  /** A ring that is pulled into the part, for an edge. */
  ring?: boolean;
  /** A dot. With `free` it goes wherever the hand goes, and `value` says nothing. */
  dot?: boolean;
  free?: (event: PointerEvent, start: PointerEvent) => void;
  /** Pixels between the place and the foot of the arrow, for what else stands there. */
  skip?: number;
  /** Where the hand is over something to stop level with: that length, and nothing otherwise. */
  upTo?: (event: PointerEvent) => number | null;
  /** The hand let go. */
  done?: () => void;
  /** CSS pixels that it stands beside its place, so that a finger does not lie on what it pulls. A thin line goes from one to the other. */
  beside?: { x: number; y: number };
};
const BIG = FINGER > 1 ? 1.5 : 1; // for a finger
const LENGTH = 62, RING = 9, DOT = 7; // CSS pixels, before that
const REACH = FINGER > 1 ? 24 : 14;
const STEEP = 0.94; // of 1: a handle that points at the eye nearer than this goes with the pointer on the screen instead
const [REST, LIT] = ["#ffb02e", "#ffe0a3"];

class Handle {
  private group = new THREE.Group();
  private arrow = new THREE.Group();
  private ring = new THREE.Group();
  private dot = new THREE.Group();
  private skin = new THREE.MeshBasicMaterial({ color: REST, depthTest: false, transparent: true });
  private rim = new THREE.MeshBasicMaterial({ color: "#1b1b1d", depthTest: false, transparent: true });
  private lead = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(1, 0, 0)]), new THREE.LineDashedMaterial({ color: REST, depthTest: false, transparent: true, opacity: 0.8, dashSize: 0.1, gapSize: 0.07 }));
  pull: Pull | null = null;
  private stopDrag: (() => void) | null = null;
  private stop: () => void;

  constructor(private stage: Stage, private grid: () => number) {
    // One pixel is one unit here; the group is scaled to keep that true.
    this.arrow.add(new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.6, LENGTH - 16, 12).translate(0, (LENGTH - 16) / 2, 0), this.skin), new THREE.Mesh(new THREE.ConeGeometry(7, 18, 20).translate(0, LENGTH - 9, 0), this.skin));
    this.ring.add(new THREE.Mesh(new THREE.TorusGeometry(RING, 2.2, 10, 40), this.skin), new THREE.Mesh(new THREE.CircleGeometry(3, 20), this.skin));
    this.dot.add(new THREE.Mesh(new THREE.CircleGeometry(DOT, 28), this.rim), new THREE.Mesh(new THREE.CircleGeometry(DOT - 2, 28), this.skin));
    this.lead.computeLineDistances();
    this.group.add(this.arrow, this.ring, this.dot, this.lead);
    this.group.traverse((child) => { child.renderOrder = 11; });
    this.dot.children.forEach((child, i) => { child.renderOrder = 12 + i; }); // over the arrows that begin there
    this.group.visible = false;
    stage.helpers.add(this.group);
    this.stop = stage.onFrame(() => this.place());
  }

  dispose() {
    this.stopDrag?.();
    this.stop();
    this.stage.helpers.remove(this.group);
    this.group.traverse((child) => (child as THREE.Mesh).geometry?.dispose());
  }

  set(pull: Pull | null) {
    this.pull = pull;
    this.group.visible = Boolean(pull);
    this.arrow.visible = !pull?.ring && !pull?.dot;
    this.ring.visible = Boolean(pull?.ring);
    this.dot.visible = Boolean(pull?.dot);
    this.lead.visible = Boolean(pull?.beside);
    this.skin.color.set(pull?.color ?? REST);
    if (!pull) this.stopDrag?.();
    this.stage.invalidate();
  }

  get dragging() { return this.stopDrag !== null; }
  /** Let go without the hand: a number is being typed instead. */
  release() { this.stopDrag?.(); }
  /** Where the handle is on screen, for tests and for keeping the card off it. */
  get ends() {
    if (!this.pull) return null;
    const base = this.base(), size = this.stage.pixelSize(base), { ring, dot, way, skip = 0 } = this.pull, on = (far: number) => this.stage.project(base.clone().addScaledVector(way, far * BIG * size));
    return ring || dot ? [on(0), on(0)] : [on(skip), on(skip + LENGTH)];
  }

  /** Where the length is nought, for the hand. */
  private root() {
    const { at, beside } = this.pull as Pull;
    return beside ? at.clone().add(this.aside(at, beside)) : at.clone();
  }
  /** So many pixels of the screen at that place, as a way in space. */
  private aside(at: THREE.Vector3, { x, y }: { x: number; y: number }) {
    const [right, up] = [new THREE.Vector3(), new THREE.Vector3()], size = this.stage.pixelSize(at);
    this.stage.camera.matrixWorld.extractBasis(right, up, new THREE.Vector3());
    return right.multiplyScalar(x * size).addScaledVector(up, -y * size);
  }
  private base() {
    const { way, value, reach = 1 } = this.pull as Pull;
    return this.root().addScaledVector(way, value * reach);
  }

  private place() {
    if (!this.pull) return;
    const base = this.base();
    this.group.position.copy(base);
    this.arrow.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), this.pull.way);
    this.arrow.position.copy(this.pull.way).multiplyScalar(this.pull.skip ?? 0);
    this.ring.quaternion.copy(this.stage.camera.quaternion);
    this.dot.quaternion.copy(this.stage.camera.quaternion);
    const size = this.stage.pixelSize(base) * BIG, { at, beside } = this.pull;
    this.group.scale.setScalar(size);
    if (!beside) return;
    const back = this.aside(at, beside).negate().divideScalar(size), long = back.length();
    this.lead.quaternion.setFromUnitVectors(new THREE.Vector3(1, 0, 0), back.normalize());
    this.lead.scale.setScalar(long);
  }

  /** How far the pointer is from it, or Infinity when that is too far. A dot wins from an arrow that begins beside it. */
  far(clientX: number, clientY: number) {
    const ends = this.ends;
    if (!ends) return Infinity;
    const { ring, dot, skip } = this.pull!, rect = this.stage.host.getBoundingClientRect(), x = clientX - rect.left, y = clientY - rect.top, [a, b] = ends;
    const dx = b.x - a.x, dy = b.y - a.y, t = Math.min(1, Math.max(ring || dot || skip ? 0 : 0.1, ((x - a.x) * dx + (y - a.y) * dy) / (dx * dx + dy * dy || 1)));
    const far = Math.hypot(a.x + dx * t - x, a.y + dy * t - y) - (ring ? RING / 2 : 0);
    return far < REACH ? far - (dot ? 4 : 0) : Infinity;
  }
  lit(on: boolean) { this.skin.color.set(on ? LIT : this.pull?.color ?? REST); }

  /** Pull from here, wherever on the part the press was. */
  grab(event: PointerEvent) {
    const pull = this.pull as Pull, off = pull.beside, { pointerId } = event;
    /** Where the hand would be if it lay on the thing itself. */
    const there = ({ clientX, clientY, altKey, shiftKey }: PointerEvent) => ({ clientX: clientX - off!.x, clientY: clientY - off!.y, altKey, shiftKey }) as PointerEvent;
    const along = pull.free ? null : this.along(event), from = pull.value, canvas = this.stage.renderer.domElement;
    this.stage.controls.enabled = false;
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return; // a second finger pulls nothing
      canvas.style.cursor = "grabbing";
      if (!along) return off ? pull.free!(there(next), there(event)) : pull.free!(next, event);
      const raw = from + along(next) * (next.shiftKey ? 0.1 : 1), step = next.altKey || !this.grid() ? 0.01 : next.shiftKey ? this.grid() / 10 : this.grid();
      this.pull?.set((!next.altKey && this.pull.upTo?.(next)) || Math.round((Math.round(raw / step) * step) * 1e6) / 1e6);
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      this.stopDrag = null;
      this.stage.controls.enabled = true;
      canvas.style.cursor = "";
    };
    const up = (next: PointerEvent) => { if (next.pointerId !== pointerId) return; end(); this.pull?.done?.(); };
    this.stopDrag = end;
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  /** How far the hand went along the handle's line since the press, in mm of the length. */
  private along(start: PointerEvent): (event: PointerEvent) => number {
    const { way, reach = 1 } = this.pull as Pull, { stage } = this, at = this.root(), from = this.base();
    const depth = Math.abs(from.clone().sub(stage.camera.position).normalize().dot(way));
    if (depth > STEEP) {
      // It points at the eye, or away from it: a small step of the hand would be a very long one on its line.
      const pixel = stage.pixelSize(from), a = stage.project(from), b = stage.project(from.clone().addScaledVector(way, 20 * pixel)), far = Math.hypot(b.x - a.x, b.y - a.y);
      const [x, y] = far > 1 ? [(b.x - a.x) / far, (b.y - a.y) / far] : [0, -1]; // straight at the eye: up the screen
      return (event) => (((event.clientX - start.clientX) * x + (event.clientY - start.clientY) * y) * pixel) / reach;
    }
    const spot = (event: PointerEvent) => {
      const { ray } = stage.ray(event.clientX, event.clientY), w = ray.origin.clone().sub(at), b = ray.direction.dot(way);
      return (way.dot(w) - b * ray.direction.dot(w)) / Math.max(1e-4, 1 - b * b); // the point of the line that is nearest to the pointer's ray
    };
    const first = spot(start);
    return (event) => (spot(event) - first) / reach;
  }
}

export class Arrow {
  private handles = new Map<string, Handle>();
  private first: Handle | undefined;

  constructor(private stage: Stage, private grid: () => number) {}

  dispose() { this.handles.forEach((handle) => handle.dispose()); }

  /** The same key stays the same handle, so the one that is held goes on under the hand. */
  set(pulls: Pull[]) {
    const now = new Map(pulls.map((pull) => [pull.key ?? "", pull]));
    for (const key of now.keys()) if (!this.handles.has(key)) this.handles.set(key, new Handle(this.stage, this.grid));
    this.handles.forEach((handle, key) => handle.set(now.get(key) ?? null));
    this.first = pulls[0] && this.handles.get(pulls[0].key ?? "");
  }

  private get held() { return [...this.handles.values()].find((handle) => handle.dragging); }
  get dragging() { return Boolean(this.held); }
  /** Let go without the hand: a number is being typed instead. */
  release() { this.held?.release(); }
  /** Where the first handle is on screen, or the one that is held; for tests and for keeping the card off it. */
  get ends() { return (this.held ?? this.first)?.ends ?? null; }
  /** Where every handle is, by its key. */
  get all() { return [...this.handles].flatMap(([key, handle]) => (handle.ends ? [{ key, ends: handle.ends }] : [])); }

  /** Called for every press and move on the canvas. A press that lands on a handle starts the pull. */
  over(event: PointerEvent) {
    if (this.dragging) return true;
    let best: Handle | null = null, near = Infinity;
    for (const handle of this.handles.values()) { const far = handle.far(event.clientX, event.clientY); if (far < near) [best, near] = [handle, far]; }
    this.handles.forEach((handle) => handle.lit(handle === best));
    if (best && event.type === "pointerdown") best.grab(event);
    return Boolean(best);
  }

  /** Pull the first one from here, wherever on the part the press was. */
  grab(event: PointerEvent) { this.first?.grab(event); }
}
