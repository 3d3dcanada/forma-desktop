// Letters on a flat face, sunk into it or standing up from it. They read upright on a side of the part, and until their
// height is typed they get the largest one that suits the face.

import * as THREE from "three";
import { textParams, type Param } from "@/doc/shapes";
import type { Op } from "@/doc/types";
import { prefs } from "@/ui/prefs";
import { studio } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import { linesOf, roomOf, thinnest, typeface } from "@/view/letters";
import { lie, reading, spanOf, type Flat } from "@/view/plane";
import { directionOf } from "@/view/resize";
import { OnFace } from "./OnFace";
import type { Edit, Field } from "./Tool";

const FIRST = { text: "TEXT", mode: "cut", letter_height: 8, depth: 0.6, font: "plain", align: "center", turn: 0 };
const PART = 0.6, LOW = 2, HIGH = 10; // of the face, and the smallest and largest height it chooses itself
const NOZZLE = 0.4, ROUNDS = 1.5; // mm that a surface may fall away under the text

export class Lettering extends OnFace {
  readonly id = "text";
  readonly title = "Text";
  protected get several() { return false; }
  private fits: boolean; // the height still follows the text and the face

  constructor(edit: Edit | null = null) {
    super(FIRST, edit);
    this.fits = !edit;
    if (!edit) return;
    let turn = 0;
    if (this.face) {
      const [right, up] = reading(this.face), own = new THREE.Vector3(1, 0, 0).transformDirection(directionOf(edit.feature));
      turn = Math.round(THREE.MathUtils.radToDeg(Math.atan2(own.dot(up), own.dot(right))) * 1000) / 1000;
    }
    this.state.set({ values: { ...this.state.get().values, mode: edit.feature.mode ?? "add", turn } });
  }

  start() {
    super.start();
    this.measure();
  }

  /** Once the typeface has come, the room it takes is known for good. */
  private measure() {
    void typeface(String(this.state.get().values.font)).ready.then(() => { if (studio.ui.get().tool === this) this.setValues({}); });
  }

  prompt() {
    if (!this.spots.length) return studio.anyScan() ? "Click where the text should go" : "Click a flat face where the text should go";
    if (!this.written) return "Type the text first";
    return this.placed ? "Drag the text, or click a distance to type it" : "Type the text. Drag it to move it, or click where it should go";
  }
  private get written() { return linesOf(this.state.get().values.text).some(Boolean); }

  fields(): Field[] {
    const { values } = this.state.get(), high = this.number("letter_height"), line = thinnest(String(values.font), high), sunk = values.mode === "cut", several = linesOf(values.text).length > 1;
    const about = (key: string, more: Partial<Field> = {}): Field => ({ ...textParams(FIRST).find((param) => param.key === key)!, ...more });
    return [
      about("text", { near: true, font: String(values.font) }),
      { key: "mode", label: "What it does", kind: "choice", value: "cut", options: [{ value: "cut", label: "Engraved" }, { value: "add", label: "Raised" }], near: true },
      about("letter_height", { near: true, help: line < NOZZLE ? `The thinnest lines are about ${formatLength(line)} wide. A ${formatLength(NOZZLE)} nozzle can leave them out.` : undefined }),
      about("depth", { near: true, label: sunk ? "Depth" : "Raised by" }),
      about("font", { help: sunk && values.font !== "stencil" ? "To cut right through, take Stencil: the middle of a plain O would fall out." : undefined }),
      ...(several ? [about("align")] : []),
      ...(this.face ? [{ key: "turn", label: "Turned by", kind: "angle" as const, value: 0, min: -360, max: 360 }] : []),
    ];
  }

  setValue(param: Param, value: number | string | boolean) {
    if (param.key === "letter_height") this.fits = false;
    super.setValue(param, value);
    if (param.key === "font") this.measure();
  }
  setValues(values: Record<string, unknown>) {
    super.setValues(this.fits ? { ...values, ...this.fitted({ ...this.state.get().values, ...values }) } : values);
  }

  /** The largest height that leaves room around the text on its face. */
  private fitted(values: Record<string, unknown>) {
    const { face } = this;
    if (!face || !linesOf(values.text).some(Boolean)) return {};
    const { width, height } = roomOf({ ...values, letter_height: 1 }), [u, w] = this.ways(face, Number(values.turn ?? 0)), step = prefs.get().units === "in" ? 25.4 / 64 : 0.5;
    if (face.round) { // the largest that the surface does not turn away from
      for (let high = HIGH; high > LOW; high -= step) { const { drop, off } = lie(face, this.spots[0] ?? face.centre, [u, w], [(width * high) / 2, (height * high) / 2]); if (!off && drop < ROUNDS) return { letter_height: high }; }
      return { letter_height: LOW };
    }
    const most = Math.min((PART * spanOf(face, u)) / width, (PART * spanOf(face, w)) / height, HIGH);
    return { letter_height: Math.max(LOW, Math.floor(most / step) * step) };
  }

  protected put(spot: THREE.Vector3) {
    super.put(spot);
    this.setValues({});
  }

  note() {
    const { face } = this;
    if (!face?.round || !this.written) return null;
    const { drop, off } = lie(face, this.spots[0], this.ways(face), this.reach());
    return off || drop > 2 * ROUNDS ? "The surface turns away under these letters. Make them smaller, or put them on a flatter place." : null;
  }

  protected moved() { this.setValues({}); }

  op(): Op | null {
    if (!this.written || !this.spots.length || !this.face && !this.placed) return null;
    const { mode, text, letter_height, depth, font, align } = this.state.get().values, params = { text, letter_height, depth, font, align }, transform = this.face ? this.place(this.spots[0]) : undefined;
    if (!this.edit) {
      const face = this.face!;
      if (!face.round) return { op: "feature.add", body: face.view.id, args: { type: "text", mode, params, transform } };
      // Flat letters on a round place: sunk ones reach the lowest spot under them, raised ones begin there.
      const { rise, drop } = lie(face, this.spots[0], this.ways(face), this.reach()), begin = mode === "cut" ? rise : -drop - 0.2, deep = Math.ceil((Number(depth) + rise + drop + (mode === "cut" ? 0 : 0.2)) * 100) / 100;
      return { op: "feature.add", body: face.view.id, args: { type: "text", mode, params: { ...params, depth: deep }, transform: this.place(this.spots[0].clone().addScaledVector(face.normal, begin)) } };
    }
    const { body, feature } = this.edit;
    return { op: "feature.update", body, args: { id: feature.id, params, mode, ...(transform && { transform: { ...feature.transform, ...transform } }) }, label: "Changed the text" };
  }

  protected ways(face: Flat, turn = this.number("turn")): [THREE.Vector3, THREE.Vector3] {
    const by = THREE.MathUtils.degToRad(turn), [u, w] = reading(face);
    return [u.applyAxisAngle(face.normal, by), w.applyAxisAngle(face.normal, by)];
  }
  protected reach(): [number, number] {
    const { width, height } = roomOf(this.state.get().values);
    return [width / 2, height / 2];
  }
  protected covers(x: number, y: number) {
    const [a, b] = this.reach();
    return Math.abs(x) < a && Math.abs(y) < b;
  }
  protected drawn(face: Flat) {
    const { matrix } = face.view.group, reach = this.reach(), gap = this.number("letter_height") / 4;
    const [a, b] = this.ways(face).map((way, i) => way.transformDirection(matrix).multiplyScalar(reach[i] + gap));
    return { radius: 0, frame: [a, b] as [THREE.Vector3, THREE.Vector3] };
  }
}
