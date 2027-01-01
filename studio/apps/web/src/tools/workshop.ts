// The workshop for scanned shapes: size, stand, hollow and fix a file, put a ring for a key on it, or a base with a name.

import * as THREE from "three";
import { textParams } from "@/doc/shapes";
import type { Body, Entry, MeshData, Op, Vec3 } from "@/doc/types";
import { scanned } from "@/ui/scan";
import { round, studio, type Cut, type Pick } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import { placement, transformOf } from "@/view/BodyView";
import { linesOf, roomOf, typeface } from "@/view/letters";
import type { Hit } from "@/view/picking";
import { axes, lie, tangent, type Flat } from "@/view/plane";
import type { PointerMode } from "@/view/Pointer";
import { OnFace } from "./OnFace";
import { Tool, type Field, type Key } from "./Tool";

type Made = { body: Body; entry: Entry; mesh: MeshData };
const many = (count: number) => count.toLocaleString("en-CA");
const vec = (at: THREE.Vector3) => at.toArray().map((value) => round(value)) as Vec3;

/** A tool for one scanned shape. When there is only one, it is that one. */
abstract class OnScan extends Tool {
  most = 1;
  protected made: Made[] = [];
  start() {
    super.start();
    const scans = studio.session?.snapshot.doc.bodies.filter((body) => body.visible && !body.locked && scanned(body)) ?? [];
    if (!this.state.get().picks.length && scans.length === 1) this.setPicks([{ body: scans[0].id, kind: "body" }]);
  }
  takes(pick: Pick) { return scanned(studio.session?.body(pick.body)); }
  want(hit: Hit): Pick | null { return scanned(hit.view.body) ? { body: hit.view.id, kind: "body" } : null; }
  click(pick: Pick) { if (pick.body !== this.view?.id) this.setPicks([{ body: pick.body, kind: "body" }]); }
  setPicks(picks: Pick[]) {
    super.setPicks(picks.map((pick) => ({ body: pick.body, kind: "body" })));
    this.made = [];
    if (this.view) this.begin();
  }
  /** A shape has been picked. */
  protected begin() {}
  protected get view() { return studio.views.get(this.state.get().picks[0]?.body ?? ""); }
  protected get mesh() { return this.view?.entry.mesh; }
  protected get after() { return this.made.find(({ body }) => body.id === this.view?.id)?.entry; }
  protected shown(made: Made[]) { this.made = made; studio.toolChanged(); }
  protected step(type: string, params: Record<string, unknown>, label?: string): Op { return { op: "feature.add", body: this.view!.id, args: { type, params }, label }; }
}

export class Size extends OnScan {
  readonly id = "size";
  readonly title = "Size";
  constructor() { super({ size: [0, 0, 0], keep: true }); }
  prompt() { return this.view ? "Type one size" : "Click the shape"; }

  /** Which of its own directions stands along X, Y and Z now, or null while it is turned askew. */
  private along(): number[] | null {
    const m = this.view!.group.matrix.elements, own = [0, 1, 2].map((i) => [0, 1, 2].findIndex((j) => Math.abs(m[j * 4 + i]) > 0.99999));
    return own.includes(-1) ? null : own;
  }
  private get old() { return this.view!.worldBox().getSize(new THREE.Vector3()).toArray(); }
  protected begin() { this.setValues({ size: this.old, ...(this.along() ? {} : { keep: true }) }); }
  fields(): Field[] {
    if (!this.view) return [];
    return [
      ...["Width", "Depth", "Height"].map((label, i): Field => ({ key: `size.${i}`, label, kind: "length", value: 0, min: 0.01, near: true })),
      ...(this.along() ? [{ key: "keep", label: "Keep the shape", kind: "switch", value: 1, near: true } as Field] : []),
    ];
  }
  setValue(param: Field, value: number | string | boolean) {
    const at = Number(param.key.split(".")[1]), { old } = this;
    if (param.key === "keep") return this.setValues(value ? { keep: true, size: old.map((mm) => (mm * this.number3(0)) / old[0]) } : { keep: false });
    if (this.state.get().values.keep) return this.setValues({ size: old.map((mm) => (mm * Number(value)) / old[at]) });
    super.setValue(param, value);
  }
  private number3(i: number) { return (this.state.get().values.size as number[])[i]; }
  op(): Op | null {
    const { view } = this;
    if (!view) return null;
    const { old } = this, by = old.map((mm, i) => this.number3(i) / mm), own = this.along() ?? [0, 1, 2], factor = [1, 1, 1];
    if (by.every((value) => Math.abs(value - 1) < 1e-6)) return null;
    own.forEach((j, i) => { factor[j] = by[i]; });
    const box = view.worldBox(), foot = box.getCenter(new THREE.Vector3()).setZ(box.min.z).applyMatrix4(view.group.matrix.clone().invert());
    // The middle of its base stays where it is.
    const last = view.body.features?.at(-1), size = [0, 1, 2].map((i) => formatLength(this.number3(i))).join(" by ");
    const op = studio.resizeOp(view.body, factor, foot.toArray(), `Made it ${size}`);
    return last?.type === "resize" ? this.stays(op, factor, foot) : op;
  }
  /** An earlier size step has a foot of its own, so the shape is moved back to where it stood. */
  private stays(op: Op, factor: number[], foot: THREE.Vector3): Op {
    const { body } = this.view!, first = new THREE.Vector3(...(body.features!.at(-1)!.params.origin as Vec3 | undefined ?? [0, 0, 0]));
    const now = first.clone().add(foot.clone().sub(first).multiply(new THREE.Vector3(...factor))), off = foot.clone().sub(now).applyMatrix4(placement({ pos: [0, 0, 0], rot: body.transform.rot }));
    if (off.length() < 1e-6) return op;
    const { pos, rot } = body.transform;
    return { op: "batch", args: { ops: [op, { op: "body.update", body: body.id, args: { transform: { pos: vec(new THREE.Vector3(...pos).add(off)), rot } } }] }, label: op.label };
  }
}

export class Stand extends OnScan {
  readonly id = "stand";
  readonly title = "Stand";
  constructor() { super({}); }
  private turned = new THREE.Matrix4();
  prompt() { return this.view ? "Click the side it should stand on, or turn it" : "Click the shape"; }
  fields(): Field[] { return []; }
  protected begin() { this.turned = this.down(this.view!.group.matrix.clone()); this.refresh(); }
  private down(matrix: THREE.Matrix4) { matrix.elements[14] -= studio.lowest(this.view!, matrix); return matrix; }
  private turn(by: THREE.Quaternion) {
    const box = this.view!.localBox.clone().applyMatrix4(this.turned), middle = box.getCenter(new THREE.Vector3()), at = new THREE.Matrix4().makeTranslation(middle);
    this.turned = this.down(at.clone().multiply(new THREE.Matrix4().makeRotationFromQuaternion(by)).multiply(at.invert()).multiply(this.turned));
    this.refresh();
  }
  keys(): Key[] {
    const about = (x: number, y: number, z: number, quarter: number) => () => this.turn(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(x, y, z), (quarter * Math.PI) / 2));
    return this.view ? [{ label: "Tip Forward", press: about(1, 0, 0, 1) }, { label: "Tip Back", press: about(1, 0, 0, -1) }, { label: "Tip Left", press: about(0, 1, 0, -1) }, { label: "Tip Right", press: about(0, 1, 0, 1) }, { label: "Turn", press: about(0, 0, 1, 1) }] : [];
  }
  get mode(): PointerMode {
    return { ...super.mode, click: (pick, _, hit) => {
      if (!pick || !hit || !this.view || pick.body !== this.view.id) { if (pick) this.click(pick); return; }
      const flat = hit.face ? hit.view.face(hit.face)?.normal : null, reach = hit.view.localBox.getSize(new THREE.Vector3()).length() / 30;
      const at = hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert()), normal = flat ? new THREE.Vector3(...flat) : tangent(hit.view, "", at, hit.normal, reach).normal;
      this.turned = hit.view.group.matrix.clone(); // what was clicked is the shape as it stands in the document
      this.turn(new THREE.Quaternion().setFromUnitVectors(normal.transformDirection(this.turned), new THREE.Vector3(0, 0, -1)));
    } };
  }
  op(): Op | null {
    const { view } = this;
    if (!view || this.turned.elements.every((value, i) => Math.abs(value - view.group.matrix.elements[i]) < 1e-6)) return null;
    return { op: "body.update", body: view.id, args: { transform: transformOf(this.turned) }, label: `Stood ${view.body.name} another way` };
  }
  protected still() { const { view } = this; return view ? [{ body: { ...view.body, transform: transformOf(this.turned) }, entry: view.entry, mesh: view.data }] : null; }
  protected madeStep() { return null; }
}

/** How full of plastic a shape is, in words. */
const full = (cubic: number) => (cubic > 1000 ? `${(cubic / 1000).toFixed(1)} cm³` : `${cubic.toFixed(0)} mm³`);

export class Hollow extends OnScan {
  readonly id = "hollow";
  readonly title = "Hollow";
  private before: Cut | null = null;
  constructor() { super({ what: "hollow", wall: 2, drain: 5 }); }
  /** The view is cut open meanwhile: outside there is nothing to see. */
  start() {
    this.before = studio.ui.get().cut;
    super.start();
  }
  stop() { super.stop(); studio.ui.set({ cut: this.before }); }
  protected begin() {
    const middle = this.view!.worldBox().getCenter(new THREE.Vector3());
    studio.ui.set({ cut: { axis: "y", normal: [0, 1, 0], at: round(middle.y, 3), flip: true } });
    this.setValues({ what: this.empty ? "fill" : "hollow" });
  }
  private get empty() { return (this.mesh?.empty ?? 0) > 0.3; }
  prompt() { return this.view ? "Type how thick the wall should be" : "Click the shape"; }
  fields(): Field[] {
    if (!this.view) return [];
    return [
      ...(this.empty ? [{ key: "what", label: "What to do", kind: "choice", value: "fill", options: [{ value: "fill", label: "Fill it in" }, { value: "hollow", label: "Hollow it again" }], near: true } as Field] : []),
      ...(this.state.get().values.what === "fill" ? [] : [{ key: "wall", label: "Wall", kind: "length", value: 2, min: 0.4, near: true } as Field, { key: "drain", label: "Drain hole", kind: "length", value: 5, min: 0, near: true, help: "Lets resin or loose powder out. 0 is no hole." } as Field]),
    ];
  }
  note() {
    const old = this.view?.entry.measured.volume, now = this.after?.measured.volume, says = this.empty ? `This one is hollow. ${Math.round(this.mesh!.empty * 100)} % of it is empty inside. ` : "";
    return old && now ? `${says}${full(old)} becomes ${full(now)}.` : says.trim() || null;
  }
  op(): Op | null {
    if (!this.view) return null;
    if (this.state.get().values.what === "fill") return this.step("fill", {});
    return this.step("hollow", { wall: this.number("wall"), drain: this.number("drain") });
  }
}

export class Fix extends OnScan {
  readonly id = "fix";
  readonly title = "Fix";
  constructor() { super({ close: true, crumbs: false, least: 1, light: false, triangles: 100000 }); }
  protected begin() {
    const { triangles, pieces } = this.mesh!;
    this.setValues({ crumbs: pieces > 1, light: false, triangles: Math.max(1000, Math.round(triangles / 2000) * 1000) });
  }
  prompt() { return !this.view ? "Click the shape" : "Choose what to fix"; }
  fields(): Field[] {
    const { mesh } = this, { crumbs, light } = this.state.get().values;
    if (!mesh) return [];
    return [
      ...(mesh.closed ? [] : [{ key: "close", label: "Close the holes", kind: "switch", value: 1, near: true } as Field]),
      ...(mesh.pieces > 1 ? [{ key: "crumbs", label: "Take away loose bits", kind: "switch", value: 1, near: true } as Field] : []),
      ...(mesh.pieces > 1 && crumbs ? [{ key: "least", label: "Smaller than, %", kind: "number", value: 1, min: 0, max: 50, near: true, help: "Of the largest piece." } as Field] : []),
      { key: "light", label: "Make it lighter", kind: "switch", value: 0, near: true },
      ...(light ? [{ key: "triangles", label: "Triangles", kind: "count", value: 100000, min: 100, max: mesh.triangles, near: true } as Field] : []),
    ];
  }
  note() {
    const { mesh } = this, now = this.after?.mesh;
    if (!mesh) return null;
    const about = (one: typeof mesh) => `${one.closed ? "closed" : "not closed"}, ${many(one.triangles)} triangles, ${one.pieces === 1 ? "one piece" : `${many(one.pieces)} pieces`}`;
    if (now) return `Now: ${about(mesh)}. After: ${about(now)}.`;
    return `It is ${about(mesh)}.${mesh.closed && mesh.pieces === 1 ? " Nothing is broken." : ""}`;
  }
  op(): Op | null {
    const { mesh } = this, { close, crumbs, light } = this.state.get().values, ops: Op[] = [];
    if (!mesh) return null;
    if ((!mesh.closed && close) || (mesh.pieces > 1 && crumbs)) ops.push(this.step("mend", { crumbs: mesh.pieces > 1 && crumbs ? this.number("least") : 0 }));
    if (light) ops.push(this.step("lighten", { triangles: this.number("triangles") }));
    return !ops.length ? null : ops.length === 1 ? ops[0] : { op: "batch", args: { ops }, label: "Fixed the shape and made it lighter" };
  }
}

/** A ring for a key, standing on the place that is clicked. */
export class Ring extends OnFace {
  readonly id = "ring";
  readonly title = "Key Ring";
  protected get several() { return false; }
  private pieces = 0;
  constructor() { super({ inside: 5, band: 2.5, thick: 3, turn: 0 }, null); }
  prompt() { return this.spots.length ? "Drag the ring to move it" : "Click where the ring should go"; }
  fields(): Field[] {
    const size = (key: string, label: string, min: number): Field => ({ key, label, kind: "length", value: 3, min, near: true });
    return [size("inside", "Hole in the ring", 1), size("band", "Width of the band", 1), size("thick", "Thickness", 1), { key: "turn", label: "Turned by", kind: "angle", value: 0, min: -180, max: 180, near: true }];
  }
  protected ways(face: Flat): [THREE.Vector3, THREE.Vector3] {
    const by = THREE.MathUtils.degToRad(this.number("turn")), [u, w] = axes(face.normal);
    return [u.applyAxisAngle(face.normal, by), w.applyAxisAngle(face.normal, by)];
  }
  /** Of the foot: where the band goes into the part. */
  protected reach(): [number, number] { return [this.number("inside") / 2, this.number("thick") / 2]; }
  protected covers(x: number, y: number) { return Math.hypot(x, y) < this.number("inside") / 2 + this.number("band"); }
  protected drawn(face: Flat) {
    const { matrix } = face.view.group, reach = this.reach(), [a, b] = this.ways(face).map((way, i) => way.transformDirection(matrix).multiplyScalar(reach[i]));
    return { radius: 0, frame: [a, b] as [THREE.Vector3, THREE.Vector3] };
  }
  op(): Op | null {
    const { face } = this, [spot] = this.spots, inner = this.number("inside") / 2, band = this.number("band");
    if (!face || !spot) return null;
    const [u, w] = this.ways(face), { drop } = lie(face, spot, [u, w], [inner * 0.6, this.number("thick") / 2]);
    // The hole begins just above the part, and the band goes in as deep as the surface falls away under it.
    const middle = spot.clone().addScaledVector(face.normal, inner + 0.3 - Math.min(drop, band)).addScaledVector(w, this.number("thick") / 2), { rot } = transformOf(new THREE.Matrix4().makeBasis(u, face.normal, w.clone().negate()));
    return { op: "feature.add", body: face.view.id, args: { type: "tube", mode: "add", name: "Key ring", params: { outer_r: inner + band, inner_r: inner, height: this.number("thick") }, transform: { pos: vec(middle), rot: { x: rot[0], y: rot[1], z: rot[2] } } }, label: "Added a key ring" };
  }
  protected shown(made: Made[]) { this.pieces = made[0]?.entry.mesh?.pieces ?? 0; studio.toolChanged(); }
  note() { return this.pieces > (this.face?.view.entry.mesh?.pieces ?? Infinity) ? "The ring does not touch the part there. Click a wider place." : null; }
}

const FOOT = 3, SINK = 1; // mm: the lower step of a base, and how deep the shape goes into its top

/** A base under the shape with a name along its front. */
export class Base extends OnScan {
  readonly id = "base";
  readonly title = "Base With a Name";
  constructor() { super({ text: "NAME", mode: "add", letter_height: 8, margin: 4, height: 6, font: "plain" }); }
  start() {
    super.start();
    void typeface("plain").ready.then(() => { if (studio.ui.get().tool === this) this.refresh(); });
  }
  prompt() { return this.view ? "Type the name" : "Click the shape"; }
  protected begin() {
    const size = this.view!.worldBox().getSize(new THREE.Vector3());
    this.setValues({ letter_height: Math.max(9, Math.min(14, Math.round(size.x / 6))) }); // under 9 mm the strokes are thinner than a wall should be
  }
  fields(): Field[] {
    if (!this.view) return [];
    const about = (key: string, more: Partial<Field>): Field => ({ ...textParams({ text: "NAME", letter_height: 8, depth: 1 }).find((param) => param.key === key)!, ...more }), { font } = this.state.get().values;
    return [
      about("text", { label: "Name", near: true, font: String(font) }),
      { key: "mode", label: "The name", kind: "choice", value: "add", options: [{ value: "add", label: "Raised" }, { value: "cut", label: "Sunk" }], near: true },
      about("letter_height", { near: true }), { key: "height", label: "Height of the base", kind: "length", value: 6, min: FOOT + 1, near: true },
      { key: "margin", label: "Room around it", kind: "length", value: 4, min: 0 }, about("font", {}),
    ];
  }
  op(): Op | null {
    const { view } = this, { text, mode, font } = this.state.get().values;
    if (!view) return null;
    const box = view.worldBox(), size = box.getSize(new THREE.Vector3()), named = linesOf(text).some(Boolean), letters = { text, letter_height: this.number("letter_height"), depth: 1, font, align: "center" }, room = named ? roomOf(letters) : { width: 0, height: 0 };
    const margin = this.number("margin"), high = this.number("height"), lip = named ? room.height + 6 : margin;
    const wide = Math.max(size.x + 2 * margin, room.width + 10), deep = size.y + margin + lip, x = (box.min.x + box.max.x) / 2, front = box.min.y - lip, y = front + deep / 2, top = box.min.z + SINK;
    // Everything is said in the shape's own frame, and then the whole is lifted until the base stands where the shape stood.
    const back = view.group.matrix.clone().invert(), { rot } = transformOf(back), own = (at: THREE.Vector3) => ({ pos: vec(at.applyMatrix4(back)), rot: { x: rot[0], y: rot[1], z: rot[2] } });
    const plate = (name: string, less: number, from: number, to: number): Op => ({ op: "feature.add", body: view.id, args: { type: "rounded_box", mode: "add", name, params: { size: [round(wide - 2 * less), round(deep - 2 * less), round(to - from)], radius: round(Math.min(wide, deep) * 0.18 - less) }, transform: own(new THREE.Vector3(x, y, top - high + from)) } });
    const ops: Op[] = [plate("Base", 0, 0, FOOT), plate("Base, upper step", 1.2, FOOT - 0.5, high)];
    if (named) ops.push({ op: "feature.add", body: view.id, args: { type: "text", mode, params: letters, transform: own(new THREE.Vector3(x, front + 1.2 + (lip - 1.2) / 2, top)) } });
    const { pos } = view.body.transform;
    ops.push({ op: "body.update", body: view.id, args: { transform: { ...view.body.transform, pos: [pos[0], pos[1], round(pos[2] + high - SINK)] } } });
    return { op: "batch", args: { ops }, label: named ? `Put it on a base that says ${linesOf(text).join(" ")}` : "Put it on a base" };
  }
  note() { return this.after?.mesh && this.after.mesh.pieces > this.mesh!.pieces ? "The shape does not touch the base. Use Stand first." : null; }
}
