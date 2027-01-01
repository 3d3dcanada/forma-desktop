// Holes for screws. Every click on a flat face puts one there; each can be dragged, and its distance to two edges is
// shown and can be typed. All of them get the same sizes, and each becomes a step of its own.

import * as THREE from "three";
import { fitOf, holeFor, keyholeFor, pocketFor, screwsFor, type Fit, type HoleKind } from "@/doc/screws";
import type { Param } from "@/doc/shapes";
import type { Feature, Op } from "@/doc/types";
import { prefs } from "@/ui/prefs";
import { studio } from "@/ui/studio";
import { formatLength } from "@/ui/units";
import { transformOf } from "@/view/BodyView";
import { lie, type Flat } from "@/view/plane";
import type { Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { OnFace } from "./OnFace";
import type { Edit, Field, Item, Key } from "./Tool";

/** These are steps of another kind: shapes that are cut out. */
type Cut = "hex" | "nut" | "slot" | "keyhole";
type Kind = HoleKind | Cut;
const CUTS: Array<{ value: Cut; label: string }> = [{ value: "nut", label: "Nut pocket" }, { value: "slot", label: "Slot" }, { value: "keyhole", label: "Keyhole" }, { value: "hex", label: "Hex" }];
const LIP = 2; // mm of material that the head of a screw hangs behind
const KINDS: Array<{ value: HoleKind; label: string }> = [{ value: "plain", label: "Plain" }, { value: "counterbore", label: "Counterbore" }, { value: "countersink", label: "Countersink" }, { value: "tapped", label: "Tapped" }, { value: "insert", label: "Heat-set insert" }];
const ABOUT: Record<Kind, string> = {
  hex: "For a hex key or a bar with six sides.", nut: "The nut drops in, and the screw goes on through.", slot: "The screw can slide in it.", keyhole: "Hangs on the head of a screw in the wall.",
  plain: "The screw goes through.", counterbore: "A socket head sits below the surface.", countersink: "A flat head sits flush.",
  tapped: "The drill size for cutting the thread afterwards.", insert: "For a brass insert that is melted in.",
};
const OWN = "own";
const mm = (value: number) => Math.round(value * 1e4) / 1e4;
const FIRST = { kind: "plain", size: "M3", fit: "normal", through: true, depth: 10, cb_diameter: 6.5, cb_depth: 3.3, cs_diameter: 6.72, cs_angle: 90, all: false, diameter: 3.4, nut_width: 5.8, nut_depth: 2.7, length: 16, turn: 0 };
/** What comes with a kind and a screw. */
function brought(values: Record<string, unknown>) {
  const size = String(values.size), { kind } = values;
  return size === OWN ? {} : kind === "nut" ? { ...holeFor("plain", size, values.fit as Fit), ...pocketFor(size) } : kind === "slot" ? holeFor("plain", size, values.fit as Fit) : kind === "keyhole" ? keyholeFor(size) : holeFor(kind as HoleKind, size, values.fit as Fit);
}
export type HolePreset = Partial<typeof FIRST>;

export class Hole extends OnFace {
  readonly id = "hole";
  readonly title = "Hole";
  protected get several() { return !this.edit && !this.face?.round; } // on a round place each hole has a direction of its own

  constructor(edit: Edit | null = null, preset: HolePreset = {}) {
    super({ ...FIRST, ...preset, ...brought({ ...FIRST, ...preset }), ...preset }, edit);
    if (!edit) return;
    const { params } = edit.feature, depth = Number(params.depth ?? 0);
    this.state.set({ values: { ...this.state.get().values, size: params.size || OWN, fit: fitOf(params), through: depth === 0, depth: depth || FIRST.depth } });
  }

  // ---- what it says about itself ----

  prompt() {
    if (this.aims) return "Click the side it should go down to";
    if (this.placed) return "Drag the hole, or click a distance to type it";
    if (this.face?.round) return "Drag the hole to move it, or click another place";
    return this.spots.length ? "Drag a hole to move it, or click a distance to type it. Click the face again for another one" : studio.anyScan() ? "Click where the hole should go" : "Click a flat face where the hole should go";
  }

  private get kind() { return this.state.get().values.kind as Kind; }
  fields(): Field[] {
    const { values } = this.state.get(), { kind } = this, inch = prefs.get().units === "in", hex = kind === "hex", cut = CUTS.some(({ value }) => value === kind), screws = hex ? [] : screwsFor(cut ? "plain" : kind as HoleKind), keyhole = kind === "keyhole";
    const near = (field: Field): Field => ({ ...field, near: true }), size = (key: string, label: string): Field => ({ key, label, kind: "length", value: Number(values[key]), min: 0.1 });
    const twins = this.twins().length;
    return [
      near({ key: "kind", label: "Kind", kind: "choice", value: kind, options: this.edit ? KINDS : [...KINDS, ...CUTS] }),
      ...(hex ? [] : [near({ key: "size", label: "Screw", kind: "choice", value: "M3", options: [...screws.filter((one) => Boolean(one.inch) === inch), ...screws.filter((one) => Boolean(one.inch) !== inch)].map((one) => ({ value: one.size, label: one.size })).concat({ value: OWN, label: "Own size" }) })]),
      ...(hex ? [{ ...near(size("diameter", "Across the flats")), help: ABOUT.hex }] : values.size === OWN ? [near(size("diameter", "Diameter"))] : []),
      ...(kind === "slot" ? [near(size("length", "Length"))] : []),
      ...(kind === "slot" || keyhole ? [near({ key: "turn", label: "Turn", kind: "angle", value: 0, min: -180, max: 180 })] : []),
      ...(kind === "nut" ? [size("nut_width", "Pocket over the flats"), size("nut_depth", "Pocket depth")] : []),
      ...(keyhole ? [size("cb_diameter", "Room for the head")] : [near({ key: "through", label: "Goes through", kind: "switch", value: 1 } as Field)]),
      ...(values.through && !keyhole ? [] : [near(size("depth", "Depth"))]),
      ...(kind !== "tapped" && kind !== "insert" && !hex && !keyhole && values.size !== OWN ? [{ key: "fit", label: "Fit", kind: "choice" as const, value: "normal", options: [{ value: "close", label: "Close" }, { value: "normal", label: "Normal" }, { value: "loose", label: "Loose" }] }] : []),
      ...(values.size === OWN || hex ? [] : [{ ...size("diameter", kind === "tapped" ? "Drill diameter" : "Hole diameter"), help: ABOUT[kind] }]),
      ...(kind === "counterbore" ? [size("cb_diameter", "Head diameter"), size("cb_depth", "Head depth")] : []),
      ...(kind === "countersink" ? [size("cs_diameter", "Head diameter"), { key: "cs_angle", label: "Head angle", kind: "angle" as const, value: 90, min: 30, max: 150 }] : []),
      ...(twins ? [{ key: "all", label: twins === 1 ? "Change the other one like it too" : `Change the ${twins} others like it too`, kind: "switch" as const, value: 0, near: true }] : []),
    ];
  }

  /** A kind or a screw brings its sizes with it. Typing one of those makes no other change. */
  setValue(param: Param, value: number | string | boolean) {
    const values = { ...this.state.get().values, [param.key]: value };
    if (value === "hex") return this.setValues({ ...values, size: OWN, through: true });
    const kind = values.kind as HoleKind, cut = CUTS.some((one) => one.value === String(kind));
    if (param.key === "kind" && values.size !== OWN && !screwsFor(cut ? "plain" : kind).some((one) => one.size === values.size)) values.size = "M3";
    if (param.key === "kind") values.through = value !== "insert" && String(value) !== "keyhole";
    if (["kind", "size", "fit"].includes(param.key)) Object.assign(values, brought(values));
    if (param.key === "kind" && values.size === OWN) Object.assign(values, { cb_diameter: mm(Number(values.diameter) * 1.8), cb_depth: Number(values.diameter), cs_diameter: Number(values.diameter) * 2 });
    this.setValues(values);
  }

  // ---- up to a side ----

  /** The next click says how deep: down to that side. */
  private aims = false;
  keys(): Key[] {
    return this.face && this.spots.length && String(this.state.get().values.kind) !== "keyhole" ? [{ label: this.aims ? "Type How Deep" : "Down to a Side", on: this.aims, press: () => this.aim(!this.aims) }] : [];
  }
  private aim(on: boolean) { this.aims = on; studio.afterTool.forEach((run) => run()); studio.toolChanged(); }
  get mode(): PointerMode {
    if (!this.aims) return super.mode;
    const flat = (hit: Hit) => Boolean(hit.face && hit.view.face(hit.face)?.surfaceType === "plane");
    return { edges: false, want: (hit) => (flat(hit) ? { body: hit.view.id, kind: "face", id: hit.face! } : null), click: (pick, _, hit) => (pick && hit ? this.downTo(hit) : studio.setNudge("Click a flat side")) };
  }
  /** Where its middle meets that side. */
  private downTo(hit: Hit) {
    const { face } = this, spot = this.spots[this.at] ?? this.spots[0], side = hit.view.face(hit.face!);
    if (!face || !spot || !side?.normal) return;
    const { matrix } = hit.view.group, from = spot.clone().applyMatrix4(face.view.group.matrix), way = face.normal.clone().transformDirection(face.view.group.matrix).negate(), normal = new THREE.Vector3(...side.normal).transformDirection(matrix);
    const deep = new THREE.Vector3(...side.center).applyMatrix4(matrix).sub(from).dot(normal) / way.dot(normal);
    if (!Number.isFinite(deep) || deep < 0.05 || deep > 1e5) return studio.setNudge("The hole does not reach that side. Click one that lies under it");
    this.setValues({ through: false, depth: mm(deep) });
    this.aim(false);
  }

  private params() {
    const { values } = this.state.get(), { kind } = this, number = (key: string) => Number(values[key]);
    return {
      kind, diameter: number("diameter"), depth: values.through ? 0 : number("depth"), size: values.size === OWN ? "" : String(values.size),
      ...(kind === "counterbore" ? { cb_diameter: number("cb_diameter"), cb_depth: number("cb_depth") } : {}),
      ...(kind === "countersink" ? { cs_diameter: number("cs_diameter"), cs_angle: number("cs_angle") } : {}),
    };
  }

  /** The other holes of this body with the same sizes, while one of them is being changed. */
  private twins(): Feature[] {
    if (!this.edit) return [];
    const { feature, body } = this.edit, same = JSON.stringify(sorted(feature.params));
    return studio.session?.body(body)?.features?.filter((one) => one.type === "hole" && one.id !== feature.id && JSON.stringify(sorted(one.params)) === same) ?? [];
  }

  op(): Op | null {
    const params = this.params(), { size, kind } = params;
    if (this.edit) {
      if (this.edit.again && !this.spots.length) return null;
      const { body, feature } = this.edit, place = this.face && this.place(this.spots[0]), args = { id: feature.id, params, ...(place ? { transform: { ...feature.transform, ...(this.edit.again ? place : { pos: place.pos }) } } : {}) };
      const twins = this.state.get().values.all ? this.twins() : [], label = `Changed ${twins.length ? `${twins.length + 1} holes` : "a hole"}`;
      return twins.length ? { op: "batch", args: { ops: [...twins.map((one) => ({ op: "feature.update", body, args: { id: one.id, params } })), { op: "feature.update", body, args }] }, label } : { op: "feature.update", body, args, label };
    }
    const { face } = this;
    if (!face || !this.spots.length) return null;
    const rise = face.round ? mm(lie(face, this.spots[0], this.ways(face), this.reach()).rise) : 0, off = (by: number) => this.spots.map((spot) => this.place(spot.clone().addScaledVector(face.normal, by)));
    const cuts = this.cuts(face, rise);
    if (cuts) {
      const what = kind === "hex" ? `${formatLength(params.diameter)} hex hole` : kind === "nut" ? `${size || formatLength(params.diameter)} nut pocket` : kind === "slot" ? `${formatLength(params.diameter)} slot` : `${size || formatLength(params.diameter)} keyhole`;
      const count = this.spots.length, label = count === 1 ? `Added a ${what}` : `Added ${count} ${what}s`;
      return cuts.length === 1 ? { ...cuts[0], label } : { op: "batch", args: { ops: cuts }, label };
    }
    if (rise && params.depth) params.depth = mm(params.depth + rise); // it begins above a surface that is not flat, and ends as deep as was asked
    const word = { plain: "hole", counterbore: "counterbored hole", countersink: "countersunk hole", tapped: "tapped hole", insert: "insert hole" }[kind as HoleKind], what = size || formatLength(params.diameter);
    const ops: Op[] = off(rise).map((transform) => ({ op: "feature.add", body: face.view.id, args: { type: "hole", mode: "cut", params, transform } }));
    return ops.length === 1 ? { ...ops[0], label: `Added a ${what} ${word}` } : { op: "batch", args: { ops }, label: `Added ${ops.length} ${what} ${word}s` };
  }

  /** The steps of a hole that no drill makes, for every place. */
  private cuts(face: Flat, rise: number): Op[] | null {
    const { values } = this.state.get(), number = (key: string) => Number(values[key]), kind = String(values.kind), size = values.size === OWN ? "" : String(values.size), wide = number("diameter");
    if (!CUTS.some(({ value }) => value === kind)) return null;
    const deep = kind === "keyhole" || !values.through ? number("depth") : Math.ceil(face.view.localBox.getSize(new THREE.Vector3()).length()), over = rise + 0.5; // clear of the surface
    const [u, w] = this.ways(face), body = face.view.id;
    // `out` is where its foot is over the surface, and `along` how far up the face.
    const cut = (spot: THREE.Vector3, type: string, params: Record<string, unknown>, name: string, out: number, along = 0, up = false): Op => {
      const { rot } = transformOf(new THREE.Matrix4().makeBasis(up ? w : u, up ? u.clone().negate() : w, face.normal)), pos = spot.clone().addScaledVector(face.normal, out).addScaledVector(w, along).toArray().map(mm);
      return { op: "feature.add", body, args: { type, mode: "cut", name, params, transform: { pos, rot: { x: rot[0], y: rot[1], z: rot[2] } } } };
    };
    const hex = (spot: THREE.Vector3, across: number, depth: number, name: string) => cut(spot, "prism", { sides: 6, radius: mm(across / Math.sqrt(3)), height: mm(depth + over) }, name, -depth);
    return this.spots.flatMap((spot) => {
      if (kind === "hex") return [hex(spot, wide, deep, `Hex hole ${formatLength(wide)}`)];
      if (kind === "slot") return [cut(spot, "slot", { length: Math.max(number("length"), wide + 0.01), width: wide, height: mm(deep + over) }, `Slot ${formatLength(wide)}`, -deep)];
      if (kind === "nut") return [
        { op: "feature.add", body, args: { type: "hole", mode: "cut", params: { kind: "plain", diameter: wide, depth: values.through ? 0 : mm(deep + rise), size }, transform: this.place(spot.clone().addScaledVector(face.normal, rise)) } } as Op,
        hex(spot, number("nut_width"), number("nut_depth"), `Nut pocket ${size || formatLength(number("nut_width"))}`),
      ];
      const head = number("cb_diameter"), under = Math.max(0.2, deep - Math.min(LIP, deep / 2)); // the head goes in below, and slides up behind the lip
      return [
        cut(spot, "cylinder", { radius: head / 2, height: mm(deep + over) }, "Keyhole, way in", (over - deep) / 2),
        cut(spot, "slot", { length: mm(head + wide), width: wide, height: mm(deep + over) }, "Keyhole, neck", -deep, head / 2, true),
        cut(spot, "slot", { length: mm(2 * head), width: head, height: mm(under) }, "Keyhole, behind the lip", -deep, head / 2, true),
      ];
    });
  }

  protected ways(face: Flat): [THREE.Vector3, THREE.Vector3] {
    const [u, w] = super.ways(face), turn = ["slot", "keyhole"].includes(String(this.state.get().values.kind)) ? THREE.MathUtils.degToRad(Number(this.state.get().values.turn) || 0) : 0;
    return turn ? [u.clone().applyAxisAngle(face.normal, turn), w.clone().applyAxisAngle(face.normal, turn)] : [u, w];
  }

  private radius() {
    const { values } = this.state.get();
    if (values.kind === "slot") return Number(values.length) / 2;
    if (values.kind === "keyhole") return Number(values.cb_diameter);
    if (values.kind === "nut") return Number(values.nut_width) / Math.sqrt(3);
    const { diameter, cb_diameter, cs_diameter } = this.params() as { diameter: number; cb_diameter?: number; cs_diameter?: number };
    return (cb_diameter ?? cs_diameter ?? diameter) / 2;
  }

  protected reach(): [number, number] { return [this.radius(), this.radius()]; }
  protected covers(x: number, y: number) { return Math.hypot(x, y) < this.radius(); }
  protected drawn() { return { radius: this.radius() }; }

  items(): Item[] {
    return this.edit ? [] : this.spots.map((_, i) => ({ name: `Hole ${i + 1}`, on: i === this.at, choose: () => { this.at = i; studio.toolChanged(); }, drop: () => this.drop(i) }));
  }
  drop(i = this.at) {
    if (this.edit || !this.spots[i]) return;
    this.spots.splice(i, 1);
    this.at = this.spots.length - 1;
    this.refresh();
  }
}

const sorted = (params: Record<string, unknown>) => Object.entries(params).filter(([, value]) => value !== null && value !== undefined).sort(([a], [b]) => (a < b ? -1 : 1));
