// Moving and turning bodies by hand. The arrows, squares and rings are three's TransformControls; pressing on a
// body and pulling slides it on the workplane. Both end here: the shown shapes follow the pointer, a number can be
// typed at any moment, and letting go sends one change.

import * as THREE from "three";
import { TransformControls } from "three/examples/jsm/controls/TransformControls.js";
import type { Transform } from "@/doc/types";
import { FINGER } from "@/ui/small";
import { placement, transformOf, type BodyView } from "./BodyView";
import { marksOf, snapOffset, type AxisIndex, type Guide, type Marks } from "./snap";
import type { Stage } from "./Stage";

const ARROW = 86; // CSS pixels from the middle to the tip
const RING = 100;
const [SQUARE, HOLD, AWAY] = FINGER > 1 ? [0.3, 0.5, 0.44] : [0.19, 0.24, 0.31]; // of the arrow: a finger holds 44 px and more
const AXES = "XYZ";
const REST = 600; // ms without an arrow key after which the steps so far are one move
const COLORS = { x: "#e5534b", y: "#57a85a", z: "#3f8ae0", active: "#ffb02e" };

type MoverOptions = {
  snapping: () => { on: boolean; grid: number };
  others: () => BodyView[];
  /** From the workplane to the world: the arrows lie along it. */
  ground: () => THREE.Matrix4;
  /** Typed text to millimetres. */
  parse: (text: string) => number | null;
  parseAngle: (text: string) => number | null;
  format: (mm: number) => string;
  /** Told when a pull starts and when it is over. */
  pulling: (kind: "move" | "turn" | "keys" | null) => void;
  commit: (moved: Array<{ id: string; transform: Transform }>, label: string) => void;
};

/** Places, distances and marks are those of the workplane. Only `pivot` and `axis` are in the world. */
type Drag = {
  kind: "move" | "turn";
  axes: AxisIndex[];
  views: BodyView[];
  base: THREE.Matrix4[];
  start: Transform[];
  pivot: THREE.Vector3;
  anchor: THREE.Vector3;
  marks: Marks;
  others: Marks[];
  raw: THREE.Vector3; // as the pointer says, before finer or snapping
  bias: THREE.Vector3; // added to raw once Shift has been let go, so nothing jumps
  held: { raw: THREE.Vector3; offset: THREE.Vector3; rawAngle: number; angle: number }; // when Shift went down
  offset: THREE.Vector3;
  rawAngle: number;
  biasAngle: number;
  angle: number;
  axis: THREE.Vector3;
  fine: boolean;
  typed: string;
  loose: boolean; // the button is up and a typed number still waits for Enter
  keys: number; // the timer that ends a move made with the arrow keys, or 0 for one with the pointer
};

export class Mover {
  private pivot = new THREE.Object3D();
  private move: TransformControls;
  private turn: TransformControls;
  private guides = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: "#ffb02e", depthTest: false, transparent: true }));
  private readout: HTMLDivElement;
  private drag: Drag | null = null;
  private views: BodyView[] = [];
  private ground = new THREE.Matrix4();
  private back = new THREE.Matrix4();
  private level = new THREE.Quaternion();
  private pointer = { x: 0, y: 0 };
  private alt = false;
  private shift = false;
  private stop: Array<() => void> = [];
  private down: { x: number; y: number } | null = null;

  constructor(private stage: Stage, private options: MoverOptions) {
    const canvas = stage.renderer.domElement;
    this.move = new TransformControls(stage.camera, canvas);
    this.turn = new TransformControls(stage.camera, canvas);
    this.turn.setMode("rotate");
    shapeHandles(this.move, this.turn);
    for (const controls of [this.move, this.turn]) {
      controls.setColors(COLORS.x, COLORS.y, COLORS.z, COLORS.active);
      controls.addEventListener("change", stage.invalidate);
      controls.addEventListener("dragging-changed", (event) => {
        stage.controls.enabled = !event.value;
        if (event.value) this.begin(controls);
        else if (this.drag) this.release();
      });
      controls.addEventListener("objectChange", () => this.follow());
    }
    this.guides.renderOrder = 10;
    this.guides.visible = false;
    stage.helpers.add(this.pivot, this.move.getHelper(), this.turn.getHelper(), this.guides);
    this.readout = document.createElement("div");
    this.readout.className = "readout";
    this.readout.setAttribute("role", "status");
    this.readout.hidden = true;
    stage.labels.appendChild(this.readout);

    const on = <K extends keyof WindowEventMap>(type: K, run: (event: WindowEventMap[K]) => void, capture = false) => {
      window.addEventListener(type, run, capture);
      this.stop.push(() => window.removeEventListener(type, run, capture));
    };
    on("pointermove", (event) => {
      this.pointer = { x: event.clientX, y: event.clientY };
      this.setModifiers(event.shiftKey, event.altKey);
      // Rings lie over the arrows in places. The arrow wins there.
      if (!this.drag && this.move.enabled) this.turn.enabled = this.move.axis === null;
    });
    on("pointerdown", (event) => {
      if (this.drag?.keys) this.finish();
      if (event.pointerType !== "touch" || !event.isPrimary || !this.views.length) return;
      // A finger lands without a move before it, so what lies under it is looked for now.
      const rect = canvas.getBoundingClientRect(), at = { x: ((event.clientX - rect.left) / rect.width) * 2 - 1, y: 1 - ((event.clientY - rect.top) / rect.height) * 2, button: 0 } as unknown as PointerEvent;
      this.pointer = { x: event.clientX, y: event.clientY };
      this.move.pointerHover(at);
      this.turn.enabled = this.move.axis === null;
      if (this.turn.enabled) this.turn.pointerHover(at);
    }, true);
    on("keydown", this.key, true);
    on("keyup", (event) => this.setModifiers(event.shiftKey, event.altKey), true);
    this.stop.push(stage.onFrame(() => this.scale()));
    this.attach([]);
  }

  dispose() {
    window.clearTimeout(this.drag?.keys);
    this.stop.forEach((run) => run());
    this.move.dispose();
    this.turn.dispose();
    this.readout.remove();
    this.stage.helpers.remove(this.pivot, this.move.getHelper(), this.turn.getHelper(), this.guides);
  }

  /** True when the pointer is on a handle, or a drag is running. */
  get busy() {
    return this.drag !== null || this.move.axis !== null || (this.turn.enabled && this.turn.axis !== null);
  }
  get dragging() {
    return this.drag?.kind ?? null;
  }
  /** Where the handles sit and how far they reach on screen, so that labels keep clear of them. */
  get place() {
    return this.views.length ? { at: this.stage.project(this.pivot.position), reach: RING + 14 } : null;
  }

  /** Points along the arrows on screen, for other handles to stay away from. */
  get arrows() {
    if (!this.views.length) return [];
    const long = this.stage.pixelSize(this.pivot.position) * ARROW;
    return [0, 1, 2].flatMap((axis) => [0, 0.33, 0.66, 1].map((part) => this.stage.project(this.pivot.position.clone().addScaledVector(this.along(axis), long * part))));
  }

  /** Off while another handle has the pointer, so that one press never does two things. */
  set idle(idle: boolean) {
    for (const controls of [this.move, this.turn]) {
      controls.enabled = !idle;
      if (idle) controls.axis = null;
    }
  }

  private along(axis: number) { return new THREE.Vector3().setFromMatrixColumn(this.ground, axis); }
  /** What a body looks like from the workplane. */
  private seen(view: BodyView) { return this.back.clone().multiply(view.group.matrix); }
  private boxOf(views: BodyView[]) { return views.reduce((all, view) => all.union(view.localBox.clone().applyMatrix4(this.seen(view))), new THREE.Box3()); }

  attach(views: BodyView[]) {
    if (this.drag) return this.apply(); // what is being moved stays where the hand has it, whatever arrived meanwhile
    this.views = views;
    this.ground = this.options.ground();
    this.back = this.ground.clone().invert();
    this.level.setFromRotationMatrix(this.ground);
    for (const controls of [this.move, this.turn]) controls.setSpace(this.level.w > 1 - 1e-12 ? "world" : "local");
    const box = this.boxOf(views);
    if (!views.length || box.isEmpty()) {
      this.move.detach();
      this.turn.detach();
      return this.stage.invalidate();
    }
    box.getCenter(this.pivot.position).setZ(box.min.z).applyMatrix4(this.ground);
    this.pivot.quaternion.copy(this.level);
    this.pivot.updateMatrixWorld();
    this.move.attach(this.pivot);
    this.turn.attach(this.pivot);
    this.stage.invalidate();
  }

  /** The handles keep their size on screen in every window. */
  private scale() {
    const unit = 0.2375 * this.stage.host.clientHeight;
    this.move.size = ARROW / unit;
    this.turn.size = (RING * 2) / unit;
    if (this.drag) this.placeReadout();
  }

  private begin(controls: TransformControls) {
    const axes = [...(controls.axis ?? "")].map((letter) => AXES.indexOf(letter) as AxisIndex);
    this.start(controls === this.move ? "move" : "turn", axes, this.views);
    this.down = { ...this.pointer };
  }

  private start(kind: Drag["kind"], axes: AxisIndex[], views: BodyView[], keys = false) {
    const marks: Marks = [[], [], []];
    for (const view of views) marksOf(view, this.seen(view)).forEach((list, axis) => marks[axis].push(...list));
    if (views.length > 1) marks.forEach((list, axis) => { marks[axis] = list.filter((mark) => mark.what === "face"); });
    const box = this.boxOf(views), anchor = box.getCenter(new THREE.Vector3()).setZ(box.min.z), pivot = anchor.clone().applyMatrix4(this.ground);
    this.drag = {
      kind, axes, views, base: views.map((view) => view.group.matrix.clone()), start: views.map(stands), pivot, anchor,
      marks, others: this.options.others().filter((view) => view.group.visible && !views.includes(view)).map((view) => marksOf(view, this.seen(view))),
      raw: new THREE.Vector3(), bias: new THREE.Vector3(), held: { raw: new THREE.Vector3(), offset: new THREE.Vector3(), rawAngle: 0, angle: 0 }, offset: new THREE.Vector3(),
      rawAngle: 0, biasAngle: 0, angle: 0, axis: this.along(axes[0] ?? 2), fine: this.shift, typed: "", loose: false, keys: 0,
    };
    this.options.pulling(keys ? "keys" : kind);
    this.showReadout();
  }

  private follow() {
    const { drag } = this;
    if (!drag || drag.typed) {
      if (drag) this.apply();
      return;
    }
    if (drag.kind === "move") drag.raw.copy(this.pivot.position).sub(drag.pivot).applyQuaternion(this.level.clone().invert());
    else {
      const by = this.pivot.quaternion.clone().multiply(this.level.clone().invert()), turned = new THREE.Vector3(by.x, by.y, by.z).dot(drag.axis);
      const angle = THREE.MathUtils.radToDeg(2 * Math.atan2(turned, by.w));
      // The quaternion forgets whole turns. Stay on the side nearest to where the drag was.
      drag.rawAngle = angle + 360 * Math.round((drag.rawAngle - angle) / 360);
    }
    this.settle();
  }

  /** From what the pointer says to where the bodies go: ten times finer with Shift, then snapping. */
  private settle() {
    const { drag, stage } = this;
    if (!drag) return;
    const { on, grid } = this.options.snapping();
    const snap = on && !this.alt;
    if (drag.kind === "turn") {
      const angle = drag.fine ? drag.held.angle + (drag.rawAngle - drag.held.rawAngle) / 10 : drag.rawAngle + drag.biasAngle;
      const step = drag.fine ? 0.5 : 5;
      drag.angle = snap ? Math.round(angle / step) * step : Math.round(angle * 100) / 100;
      this.showGuides([]);
    } else {
      const wanted = drag.fine ? drag.raw.clone().sub(drag.held.raw).divideScalar(10).add(drag.held.offset) : drag.raw.clone().add(drag.bias);
      const reach = stage.pixelSize(drag.pivot) * 8;
      const step = drag.fine ? grid / 10 : grid;
      const snapped = snap ? snapOffset(wanted, drag.axes, drag.marks, drag.others, { reach: drag.fine ? 0 : reach, grid: step, anchor: drag.anchor }) : { offset: wanted, guides: [] };
      drag.offset.copy(snapped.offset);
      this.showGuides(snapped.guides);
    }
    this.apply();
  }

  private apply() {
    const { drag } = this;
    if (!drag) return;
    const change = this.change(drag);
    drag.views.forEach((view, i) => {
      view.group.matrix.multiplyMatrices(change, drag.base[i]);
      view.group.matrixWorldNeedsUpdate = true;
    });
    if (drag.kind === "move") {
      this.pivot.position.copy(drag.pivot).add(this.gone(drag));
    }
    this.placeReadout();
    this.stage.invalidate();
  }

  /** The move so far, in the world. */
  private gone(drag: Drag) { return drag.offset.clone().applyQuaternion(this.level); }
  private change(drag: Drag) {
    if (drag.kind === "move") return new THREE.Matrix4().makeTranslation(this.gone(drag));
    return new THREE.Matrix4().makeTranslation(drag.pivot).multiply(new THREE.Matrix4().makeRotationAxis(drag.axis, THREE.MathUtils.degToRad(drag.angle))).multiply(new THREE.Matrix4().makeTranslation(drag.pivot.clone().negate()));
  }

  private setModifiers(shift: boolean, alt: boolean) {
    const { drag } = this;
    const changed = this.alt !== alt || (drag && drag.fine !== shift);
    this.alt = alt;
    this.shift = shift;
    if (!drag || !changed || drag.keys) return;
    if (shift && !drag.fine) drag.held = { raw: drag.raw.clone(), offset: drag.offset.clone(), rawAngle: drag.rawAngle, angle: drag.angle };
    if (!shift && drag.fine) {
      drag.bias.copy(drag.offset).sub(drag.raw);
      drag.biasAngle = drag.angle - drag.rawAngle;
    }
    drag.fine = shift;
    if (!drag.typed) this.settle();
  }

  private release() {
    const { drag } = this;
    if (!drag) return;
    this.stage.controls.enabled = true;
    if (drag.typed) {
      drag.loose = true; // the number is not finished yet; Enter or Escape ends it
      this.showReadout();
      return;
    }
    const pressed = this.down && Math.hypot(this.pointer.x - this.down.x, this.pointer.y - this.down.y) < 4;
    if (pressed && drag.kind === "move" && drag.axes.length === 1) {
      // A press on an arrow without pulling asks for the number instead.
      drag.offset.set(0, 0, 0);
      drag.loose = true;
      this.apply();
      this.showReadout();
      return;
    }
    this.finish();
  }

  private finish() {
    const { drag } = this;
    if (!drag) return;
    this.end();
    const still = drag.kind === "move" ? drag.offset.length() < 1e-9 : Math.abs(drag.angle) < 1e-9;
    if (still) {
      drag.views.forEach((view, i) => view.group.matrix.copy(drag.base[i]));
      return this.attach(this.views);
    }
    const change = this.change(drag), gone = this.gone(drag);
    const moved = drag.views.map((view, i) => ({
      id: view.id,
      transform: drag.kind === "move"
        ? { pos: drag.start[i].pos.map((value, axis) => clean(value + gone.getComponent(axis))) as Transform["pos"], rot: drag.start[i].rot }
        : transformOf(new THREE.Matrix4().multiplyMatrices(change, drag.base[i])),
    }));
    const who = drag.views.length === 1 ? drag.views[0].body.name : `${drag.views.length} bodies`;
    this.options.commit(moved, `${drag.kind === "move" ? "Moved" : "Turned"} ${who}`);
  }

  cancel() {
    const { drag } = this;
    if (!drag) return;
    this.end();
    drag.views.forEach((view, i) => { view.group.matrix.copy(drag.base[i]); view.group.matrixWorldNeedsUpdate = true; });
    this.attach(this.views);
  }

  private end() {
    window.clearTimeout(this.drag?.keys);
    this.drag = null;
    this.options.pulling(null);
    this.readout.hidden = true;
    this.showGuides([]);
    this.stage.controls.enabled = true;
    for (const controls of [this.move, this.turn]) {
      controls.dragging = false;
      controls.axis = null;
    }
    this.stage.invalidate();
  }

  // ---- sliding a body on the workplane ----

  /** Start sliding: `grab` is the point on the body that stays under the pointer. */
  slide(views: BodyView[], grab: THREE.Vector3) {
    this.start("move", [0, 1], views);
    this.down = null;
    const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(this.along(2), grab), level = this.level.clone().invert();
    const to = new THREE.Vector3();
    const move = (event: PointerEvent) => {
      if (!this.drag || this.drag.typed) return;
      if (!this.stage.ray(event.clientX, event.clientY).ray.intersectPlane(plane, to)) return;
      this.drag.raw.copy(to).sub(grab).applyQuaternion(level).setZ(0);
      this.settle();
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      this.release();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  // ---- the arrow keys ----

  /** One step along an axis. Steps that follow each other quickly become one move, with one undo. */
  nudge(views: BodyView[], axis: AxisIndex, by: number) {
    if (this.drag && !this.drag.keys) return;
    if (!this.drag) this.start("move", [], views, true);
    const drag = this.drag!;
    if (!drag.axes.includes(axis)) drag.axes = [...drag.axes, axis].sort();
    drag.offset.setComponent(axis, clean(drag.offset.getComponent(axis) + by));
    window.clearTimeout(drag.keys);
    drag.keys = window.setTimeout(() => this.finish(), REST);
    this.apply();
  }

  // ---- typing ----

  private key = (event: KeyboardEvent) => {
    this.setModifiers(event.shiftKey, event.altKey);
    const { drag } = this;
    if (!drag) return;
    const take = () => { event.preventDefault(); event.stopImmediatePropagation(); };
    if (drag.keys && /^(Arrow|Page|Shift|Control|Alt|Meta)/.test(event.key)) return;
    if (event.key === "Escape" || (drag.keys && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z")) {
      take();
      return this.cancel();
    }
    if (event.key === "Enter") {
      take();
      if (!this.read(drag)) return this.readout.classList.add("wrong");
      return this.finish();
    }
    if (drag.keys) return this.finish(); // another command: it gets the part where it is now
    if (event.key === "Backspace") {
      take();
      drag.typed = drag.typed.slice(0, -1);
    } else if (/^[-+*/().,\d "a-z]$/i.test(event.key) && !event.ctrlKey && !event.metaKey) {
      take();
      drag.typed += event.key;
    } else return;
    this.readout.classList.remove("wrong");
    if (!drag.typed) this.settle();
    else if (this.read(drag)) this.apply();
    this.showReadout();
  };

  /** Put the typed number into the drag. Two numbers with a space between them set both directions of a square. */
  private read(drag: Drag) {
    if (!drag.typed) return true;
    if (drag.kind === "turn") {
      const angle = this.options.parseAngle(drag.typed);
      if (angle === null) return false;
      drag.angle = angle;
      return true;
    }
    const parts = drag.axes.length > 1 ? drag.typed.trim().split(/\s+/) : [drag.typed];
    const values = parts.map(this.options.parse);
    if (values.some((value) => value === null) || values.length > drag.axes.length) return false;
    // The sign follows the way the body is being pulled, so "10" goes where the pointer went.
    drag.axes.forEach((axis, i) => {
      const value = values[i];
      if (value === undefined || value === null) return drag.offset.setComponent(axis, i === 0 ? 0 : drag.offset.getComponent(axis));
      const back = drag.raw.getComponent(axis) < 0 && !/^\s*[-+]/.test(parts[i]);
      drag.offset.setComponent(axis, clean(back ? -value : value));
    });
    return true;
  }

  // ---- what is shown beside the pointer ----

  private showReadout() {
    this.readout.hidden = !this.drag;
    this.placeReadout();
  }

  private placeReadout() {
    const { drag, readout } = this;
    if (!drag) return;
    const text = drag.typed
      ? `${drag.typed}▏`
      : drag.kind === "turn"
        ? `${drag.angle.toFixed(1).replace(/\.0$/, "")}°`
        : drag.axes.map((axis) => (drag.axes.length > 1 ? `${AXES[axis]} ` : "") + this.options.format(drag.offset.getComponent(axis))).join("   ");
    const more = drag.loose || drag.typed ? "Enter to set, Escape to leave" : "";
    // Read the layout first and write last, so the browser lays out the page once per frame. The label's size is that of the frame before.
    const rect = this.stage.host.getBoundingClientRect();
    const from = drag.keys ? this.stage.project(this.pivot.position) : { x: this.pointer.x - rect.left, y: this.pointer.y - rect.top }; // the arrow keys work without a pointer
    const x = Math.min(from.x + 18, rect.width - readout.offsetWidth - 8), y = Math.min(from.y + 18, rect.height - readout.offsetHeight - 8);
    readout.replaceChildren(document.createTextNode(drag.loose && !drag.typed ? "Type a distance▏" : text));
    if (more) readout.appendChild(Object.assign(document.createElement("small"), { textContent: more }));
    readout.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  }

  private showGuides(guides: Guide[]) {
    this.guides.visible = guides.length > 0;
    if (!guides.length) return;
    this.guides.geometry.dispose();
    this.guides.geometry = new THREE.BufferGeometry().setFromPoints(guides.flatMap((guide) => [guide.from.applyMatrix4(this.ground), guide.to.applyMatrix4(this.ground)]));
  }
}

/** Where a body stands on screen. That is ahead of the document while a move that was just sent is not answered yet. */
const stands = (view: BodyView) => (view.group.matrix.equals(placement(view.body.transform)) ? structuredClone(view.body.transform) : transformOf(view.group.matrix));

const clean = (value: number) => { const r = Math.round(value * 1e6) / 1e6; return Object.is(r, -0) ? 0 : r; };

/** Thicker arrows pointing one way, squares between them, half rings outside. The middle handles are left out. */
function shapeHandles(move: TransformControls, turn: TransformControls) {
  type Internals = { _gizmo: { gizmo: Record<string, THREE.Object3D>; picker: Record<string, THREE.Object3D> } };
  const parts = (controls: TransformControls) => (controls as unknown as Internals)._gizmo;
  const swap = (root: THREE.Object3D, name: string, geometries: THREE.BufferGeometry[]) => {
    const old = root.children.filter((child) => child.name === name) as THREE.Mesh[];
    if (!old.length) return;
    const { material } = old[0];
    root.remove(...old);
    for (const geometry of geometries) {
      const mesh = new THREE.Mesh(geometry, material);
      mesh.name = name;
      mesh.renderOrder = Infinity;
      root.add(mesh);
    }
  };
  const along: Record<string, THREE.Matrix4> = { X: new THREE.Matrix4().makeRotationZ(-Math.PI / 2), Y: new THREE.Matrix4(), Z: new THREE.Matrix4().makeRotationX(Math.PI / 2) };
  const flat: Record<string, [THREE.Matrix4, THREE.Vector3]> = {
    XY: [new THREE.Matrix4(), new THREE.Vector3(1, 1, 0)], YZ: [new THREE.Matrix4().makeRotationY(Math.PI / 2), new THREE.Vector3(0, 1, 1)], XZ: [new THREE.Matrix4().makeRotationX(Math.PI / 2), new THREE.Vector3(1, 0, 1)],
  };
  const { gizmo, picker } = parts(move);
  for (const [name, matrix] of Object.entries(along)) {
    swap(gizmo.translate, name, [new THREE.CylinderGeometry(0.016, 0.016, 0.72, 10).translate(0, 0.46, 0).applyMatrix4(matrix), new THREE.ConeGeometry(0.062, 0.2, 20).translate(0, 0.9, 0).applyMatrix4(matrix)]);
    swap(picker.translate, name, [(FINGER > 1 ? new THREE.CylinderGeometry(0.26, 0.24, 0.72, 8).translate(0, 0.74, 0) : new THREE.CylinderGeometry(0.1, 0.07, 0.86, 8).translate(0, 0.58, 0)).applyMatrix4(matrix)]);
  }
  for (const [name, [matrix, at]] of Object.entries(flat)) {
    swap(gizmo.translate, name, [new THREE.PlaneGeometry(SQUARE, SQUARE).applyMatrix4(matrix).translate(...at.clone().multiplyScalar(AWAY).toArray())]);
    swap(picker.translate, name, [new THREE.BoxGeometry(HOLD, HOLD, 0.01).applyMatrix4(matrix).translate(...at.clone().multiplyScalar(AWAY).toArray())]);
  }
  for (const root of [gizmo.translate, picker.translate]) root.remove(...root.children.filter((child) => child.name === "XYZ"));
  const rings = parts(turn);
  for (const root of [rings.gizmo.rotate, rings.picker.rotate]) root.remove(...root.children.filter((child) => child.name === "E" || child.name === "XYZE"));
  const lay = (geometry: THREE.BufferGeometry) => geometry.rotateY(Math.PI / 2).rotateX(Math.PI / 2);
  const ring = (matrix: THREE.Matrix4) => [lay(new THREE.TorusGeometry(0.5, 0.0065, 6, 48, Math.PI)).applyMatrix4(matrix)];
  swap(rings.gizmo.rotate, "X", ring(new THREE.Matrix4()));
  swap(rings.gizmo.rotate, "Y", ring(new THREE.Matrix4().makeRotationZ(-Math.PI / 2)));
  swap(rings.gizmo.rotate, "Z", ring(new THREE.Matrix4().makeRotationY(Math.PI / 2)));
  const reach = (matrix: THREE.Matrix4) => [new THREE.TorusGeometry(0.5, FINGER > 1 ? 0.11 : 0.045, 4, 32).applyMatrix4(matrix)];
  swap(rings.picker.rotate, "X", reach(new THREE.Matrix4().makeRotationY(Math.PI / 2)));
  swap(rings.picker.rotate, "Y", reach(new THREE.Matrix4().makeRotationX(Math.PI / 2)));
  swap(rings.picker.rotate, "Z", reach(new THREE.Matrix4()));
}
