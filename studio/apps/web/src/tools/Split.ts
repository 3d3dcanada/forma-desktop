// Cutting a part into pieces that fit the printer, with loose pins that line them up again, or cutting an end off it.

import * as THREE from "three";
import type { Body, Entry, Feature, MeshData, Op, Vec3 } from "@/doc/types";
import { checks } from "@/ui/checks";
import { round, studio, type Pick } from "@/ui/studio";
import { formatLength, parseLength } from "@/ui/units";
import type { Pull } from "@/view/Arrow";
import { placement, type BodyView } from "@/view/BodyView";
import { boxDims, type Dim } from "@/view/Dims";
import type { Mark } from "@/view/Marks";
import type { Hit } from "@/view/picking";
import { Tool, type Edit, type Field } from "./Tool";

const MOST = 20; // pieces, as many as the service makes at once
const EDGE = 0.2; // mm. A cut closer to an end takes off nothing
const AXES: Record<string, { normal: Vec3; low: string; high: string }> = {
  x: { normal: [1, 0, 0], low: "Left", high: "Right" }, y: { normal: [0, 1, 0], low: "Front", high: "Back" }, z: { normal: [0, 0, 1], low: "Bottom", high: "Top" },
};

type Made = { body: Body; entry: Entry; mesh: MeshData };
/** The body in a frame of its own whose Z goes through the cuts: how far it reaches there, and where that frame is in the world. */
type Across = { normal: Vec3; box: THREE.Box3; matrix: THREE.Matrix4 };

function across(view: BodyView, normal: Vec3): Across {
  const way = new THREE.Vector3(...normal), side = new THREE.Vector3(0, Math.abs(way.z) < 0.9 ? 0 : 1, Math.abs(way.z) < 0.9 ? 1 : 0).cross(way).normalize();
  const turn = new THREE.Matrix4().makeBasis(side, way.clone().cross(side), way);
  return { normal, box: reach(view.data.positions, turn.clone().transpose()), matrix: view.group.matrix.clone().multiply(turn) };
}
function reach(positions: Float32Array, matrix: THREE.Matrix4) {
  const box = new THREE.Box3(), at = new THREE.Vector3();
  for (let i = 0; i < positions.length; i += 3) box.expandByPoint(at.fromArray(positions, i).applyMatrix4(matrix));
  return box;
}

/** Whether a block of this size stands on the bed, turned as it suits. */
function fits([wide, deep, high]: number[], [bedWide, bedDeep, bedHigh]: Vec3) {
  if (high > bedHigh + 1e-3) return false;
  for (let turn = 0; turn < 180; turn += 1) {
    const c = Math.abs(Math.cos((turn * Math.PI) / 180)), s = Math.abs(Math.sin((turn * Math.PI) / 180));
    if (wide * c + deep * s <= bedWide + 1e-3 && wide * s + deep * c <= bedDeep + 1e-3) return true;
  }
  return false;
}
const sizeOf = ({ body, mesh }: Made) => reach(mesh.positions, placement(body.transform)).getSize(new THREE.Vector3()).toArray();

export class Split extends Tool {
  readonly id = "split";
  readonly title: string;
  most = 1;
  private known: { data: MeshData; matrix: string; way: string; place: Across } | null = null;
  private made: Made[] = [];

  /** `pegs`: the pins are chosen for the shape, as the workshop for scanned shapes does it. */
  constructor(private pegs = false) {
    super({ way: "x", pieces: 2, cuts: [], even: true, keep: "all", pins: true, diameter: 4, gap: 0.2 });
    this.title = pegs ? "Cut" : "Split";
  }

  start() {
    super.start();
    const [pick] = this.state.get().picks;
    // A face that was selected before is where to cut only when there is something on both sides of it.
    if (pick?.kind === "face" && this.state.get().values.even) this.setPicks([{ body: pick.body, kind: "body" }]);
    void checks.load().then(() => {
      if (studio.ui.get().tool !== this) return;
      this.setValues({ gap: checks.clearance() });
      if (this.state.get().values.even) this.setValues({ way: this.state.get().values.way });
    });
  }

  takes(pick: Pick) { return pick.kind === "body" || (pick.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"); }
  want(hit: Hit): Pick | null {
    if (this.view?.id !== hit.view.id) return { body: hit.view.id, kind: "body" };
    const face: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null;
    return face && this.takes(face) ? face : null;
  }
  click(pick: Pick) {
    super.click(pick);
    if (!this.state.get().picks.length) this.setPicks([{ body: pick.body, kind: "body" }]); // the same face again: not along it after all
  }
  setPicks(picks: Pick[]) {
    super.setPicks(picks);
    const [pick] = this.state.get().picks, view = this.view;
    if (!view) return;
    const size = view.worldBox().getSize(new THREE.Vector3());
    this.setValues({ way: pick.kind === "face" ? "face" : size.x >= size.y && size.x >= size.z ? "x" : size.y >= size.z ? "y" : "z" });
  }

  setValues(values: Record<string, unknown>) {
    if (this.view && ("way" in values || "pieces" in values)) {
      const way = String(values.way ?? this.state.get().values.way), { box } = this.place(way)!, long = box.max.z - box.min.z;
      const face = way === "face" ? this.face : undefined, on = face?.normal ? new THREE.Vector3(...face.center).dot(new THREE.Vector3(...face.normal)) - box.min.z : 0;
      if (!("pieces" in values) && on > EDGE && on < long - EDGE) values = { ...values, pieces: 2, cuts: [round(on, 4)], even: false };
      else {
        const pieces = Number(values.pieces ?? this.enough(way));
        values = { ...values, pieces, cuts: Array.from({ length: pieces - 1 }, (_, i) => round((long * (i + 1)) / pieces, 4)), even: true };
      }
    } else if ("cuts" in values) values = { ...values, even: false };
    super.setValues(values);
  }
  /** Into how many pieces it has to go this way until each fits the printer, or two when cuts this way are not enough. */
  private enough(way: string) {
    const machine = checks.machine()?.size, size = this.view!.worldBox().getSize(new THREE.Vector3()).toArray(), axis = "xyz".indexOf(way), whole = size[axis];
    for (let pieces = 2; machine && axis >= 0 && pieces <= MOST; pieces += 1) {
      size[axis] = whole / pieces;
      if (fits(size, machine)) return pieces;
    }
    return 2;
  }

  private get view() { return studio.views.get(this.state.get().picks[0]?.body ?? ""); }
  private get face() { const [pick] = this.state.get().picks; return pick?.kind === "face" ? this.view?.face(pick.id) : undefined; }
  private get cuts() { return this.state.get().values.cuts as number[]; }
  private place(way = String(this.state.get().values.way)): Across | null {
    const { view, face } = this;
    if (!view) return null;
    const matrix = view.group.matrix.elements.join(), key = way === "face" ? `${face?.normal}` : way;
    if (this.known?.data === view.data && this.known.matrix === matrix && this.known.way === key) return this.known.place;
    const normal = way === "face" ? (face?.normal ?? AXES.z.normal) : new THREE.Vector3(...AXES[way].normal).transformDirection(view.group.matrix.clone().invert()).toArray();
    const place = across(view, normal.map((value) => round(value, 9)) as Vec3);
    this.known = { data: view.data, matrix, way: key, place };
    return place;
  }

  prompt() {
    if (!this.view) return `Click the ${this.pegs ? "shape to cut" : "body to split"}`;
    return this.cuts.length === 1 ? "Pull the arrow to move the cut, or click a flat face to cut along it" : "Click a length on the part to change it";
  }
  fields(): Field[] {
    const place = this.place(), { way, keep, pins } = this.state.get().values;
    if (!place) return [];
    const one = this.cuts.length === 1, whole = !one || keep === "all", { low, high } = AXES[String(way)] ?? { low: "Behind", high: "In front" };
    return [
      { key: "way", label: "Pieces along", kind: "choice", value: "x", near: true, options: [{ value: "x", label: "X, sideways" }, { value: "y", label: "Y, back" }, { value: "z", label: "Z, up" }, ...(this.face ? [{ value: "face", label: "Face" }] : [])] },
      { key: "pieces", label: "Pieces", kind: "count", value: 2, min: 2, max: MOST, near: true, help: this.room() },
      ...(one ? [{ key: "cuts.0", label: way === "face" ? "Behind cut" : `${low} piece`, kind: "length", value: 0, min: EDGE, max: round(place.box.max.z - place.box.min.z - EDGE, 4), near: true } as Field,
        { key: "keep", label: "Keep", kind: "choice", value: "all", options: [{ value: "all", label: "Both" }, { value: "low", label: low }, { value: "high", label: high }] } as Field] : []),
      ...(whole ? [{ key: "pins", label: this.pegs ? "Pegs to line them up" : "Pins to line them up", kind: "switch", value: 1, help: this.pinned() } as Field] : []),
      ...(whole && pins && !this.pegs ? [{ key: "diameter", label: "Pin diameter", kind: "length", value: 4, min: 1 } as Field, { key: "gap", label: "Gap around a pin", kind: "length", value: 0.2, min: 0 } as Field] : []),
    ];
  }
  /** What the last preview made: first the pieces, then their pins. */
  private get pieces() { return this.made.slice(0, this.state.get().values.keep === "all" ? this.cuts.length + 1 : 1); }
  protected shown(made: Made[]) { this.made = made; }
  private room() {
    const machine = checks.machine(), { pieces } = this;
    if (!machine?.size || !pieces.length) return undefined;
    const size = machine.size, big = pieces.findIndex((piece) => !fits(sizeOf(piece), size)), name = machine.name;
    if (big >= 0) return `${pieces.length > 1 ? `Piece ${big + 1}` : "What stays"} is ${sizeOf(pieces[big]).map((mm) => formatLength(mm)).join(" by ")}: too big for the ${name} as it stands.`;
    return `${pieces.length === 1 ? "What stays fits" : pieces.length === 2 ? "Both fit" : `All ${pieces.length} fit`} the ${name}.`;
  }
  private pinned() {
    const { pieces, made } = this, pins = made.length - pieces.length;
    if (this.pegs && pieces.length && this.state.get().values.pins) {
      const thick = [...new Set(made.slice(pieces.length).map((peg) => sizeOf(peg).sort((a, b) => a - b)[0]))].map((mm) => formatLength(mm)).join(" and ");
      return pins ? `${pins} loose peg${pins > 1 ? "s" : ""}, ${thick} thick. Print ${pins > 1 ? "them" : "it"} lying down and push ${pins > 1 ? "them" : "it"} in.` : "There is no room for pegs in this cut. Glue it.";
    }
    if (!pieces.length || !this.state.get().values.pins) return "Loose pins that go into both sides of a cut.";
    return pins ? (pins === 1 ? "One pin, a body of its own. Print it lying down: it is strongest that way." : `${pins} pins, each a body of its own. Print them lying down: they are strongest that way.`) : "The cut has no room for a pin this thick.";
  }

  op(): Op | null {
    const place = this.place(), { view, cuts } = this, { even, pieces, keep, pins, diameter, gap } = this.state.get().values;
    if (!place || !view) return null;
    const { normal, box: { min: { z: low } } } = place;
    if (cuts.length === 1 && keep !== "all") {
      return { op: "feature.add", body: view.id, args: { type: "trim", params: { origin: normal.map((value) => round(value * (low + cuts[0]))), normal: keep === "high" ? normal : normal.map((value) => 0 - value) } }, label: `Cut an end off ${view.body.name}` };
    }
    return { op: "body.split", body: view.id, args: { normal, ...(even ? { pieces } : { at: cuts.map((cut) => round(low + cut)) }), pins: pins ? (this.pegs ? { pegs: true } : { diameter, gap }) : null } };
  }
  async ok() {
    const { cuts } = this, apart = cuts.length > 1 || this.state.get().values.keep === "all";
    await super.ok();
    if (apart && !studio.ui.get().tool) studio.setNudge("Press E to pull the pieces apart and look between them.");
  }
  protected madeStep(body: string) { return this.state.get().values.keep === "all" ? null : super.madeStep(body); }

  /** A place in the frame of the cuts, in the world. */
  private at({ box, matrix }: Across, along: number, x = 0, y = 0) {
    const middle = box.getCenter(new THREE.Vector3()), half = box.getSize(new THREE.Vector3()).multiplyScalar(0.5);
    return new THREE.Vector3(middle.x + x * half.x, middle.y + y * half.y, box.min.z + along).applyMatrix4(matrix);
  }
  near() {
    const place = this.place();
    return place && this.cuts.length === 1 ? [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => this.at(place, this.cuts[0], x, y)) : super.near();
  }
  pull(): Pull | null {
    const place = this.place();
    if (!place || this.cuts.length !== 1) return null;
    const most = place.box.max.z - place.box.min.z - EDGE;
    return { at: this.at(place, 0), way: new THREE.Vector3(0, 0, 1).transformDirection(place.matrix), value: this.cuts[0], set: (cut) => this.setValues({ cuts: [Math.min(most, Math.max(EDGE, cut))] }) };
  }
  marks(): Mark[] {
    const place = this.place();
    if (!place) return [];
    const way = new THREE.Vector3(0, 0, 1).transformDirection(place.matrix);
    const cuts = this.cuts.map((cut): Mark => { const at = this.at(place, cut); return { at, way, radius: 0, on: true, frame: [this.at(place, cut, 1.04).sub(at), this.at(place, cut, 0, 1.04).sub(at)] }; });
    const pins = this.made.slice(this.pieces.length).flatMap(({ body, entry }): Mark[] => {
      const side = entry.faces.find((face) => face.radius);
      return side?.radius ? [{ at: new THREE.Vector3(...side.center).applyMatrix4(placement(body.transform)), way, radius: side.radius, on: false }] : [];
    });
    return [...cuts, ...pins];
  }
  /** How long each piece is. A typed length moves the cut behind that piece, and for the last one the cut before it. */
  dims(): Dim[] {
    const place = this.place(), eye = studio.stage?.camera.position;
    if (!place || !eye) return [];
    const { cuts } = this, { from, to, away } = boxDims(place.box, place.matrix, eye).height, long = place.box.max.z - place.box.min.z, ends = [0, ...cuts, long];
    return ends.slice(1).map((end, i): Dim => ({
      id: `piece${i}`, name: `Piece ${i + 1}`, away, text: formatLength(end - ends[i]), from: from.clone().lerp(to, ends[i] / long), to: from.clone().lerp(to, end / long),
      set: (typed) => {
        const mm = parseLength(typed), next = [...cuts];
        if (mm === null) return false;
        if (i < cuts.length) next[i] = round(ends[i] + mm, 4); else next[i - 1] = round(long - mm, 4);
        if ([0, ...next, long].some((value, at, all) => at > 0 && value - all[at - 1] < EDGE)) return false;
        this.setValues({ cuts: next });
        return true;
      },
    }));
  }
}

/** A cut that is there already: moved along, or turned about so that the other side stays. */
export class Recut extends Tool {
  readonly id = "trim";
  readonly title = "Cut";
  readonly edit: Edit;
  constructor(edit: Edit) { super({ far: 0, flip: false }, edit); this.edit = edit; }
  private get step() { return this.edit.feature as Feature & { params: { origin: Vec3; normal: Vec3 } }; }
  prompt() { return "Pull the arrow to move the cut"; }
  fields(): Field[] { return [{ key: "far", label: "Move the cut", kind: "length", value: 0, near: true }, { key: "flip", label: "Other side", kind: "switch", value: 0, near: true }]; }
  takes() { return false; }
  want() { return null; }
  op(): Op {
    const { origin, normal } = this.step.params, way = new THREE.Vector3(...normal).normalize(), at = new THREE.Vector3(...origin).addScaledVector(way, -this.number("far"));
    const side = this.state.get().values.flip ? way.negate() : way;
    return studio.featureOp(this.edit.body, this.step, { params: { origin: at.toArray().map((value) => round(value)), normal: side.toArray().map((value) => round(value, 9)) } });
  }
  near() { const pull = this.pull(); return pull ? [pull.at.clone().addScaledVector(pull.way, pull.value)] : []; }
  pull(): Pull | null {
    const view = studio.views.get(this.edit.body), { origin, normal } = this.step.params;
    if (!view) return null;
    // On the cut, across from the middle of what is left; away from it the part grows.
    const way = new THREE.Vector3(...normal).normalize(), at = view.localBox.getCenter(new THREE.Vector3());
    at.addScaledVector(way, new THREE.Vector3(...origin).sub(at).dot(way));
    return { at: at.applyMatrix4(view.group.matrix), way: way.negate().transformDirection(view.group.matrix), value: this.number("far"), set: (far) => this.setValues({ far }) };
  }
}
