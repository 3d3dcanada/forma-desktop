// Draw on a face or on the workplane, then pull the drawing into the third direction. The drawing itself is worked out
// in src/sketch; this turns clicks, keys and typed numbers into changes to it.

import * as THREE from "three";
import type { Entry as Made, Feature, Op, Vec3 } from "@/doc/types";
import { close, extend, fromProfiles, mirror, missing, offers, offset, round, sizeOf, trim, weld, type Change, type Offer } from "@/sketch/change";
import { arrival, KITS, type DrawId, type Entry, type Typed } from "@/sketch/draw";
import { begun, beside as another, withShape, type Laid, type Shape } from "@/sketch/laid";
import { addCurve, addPoint, addRule, apart, between, copy, heading, isAxis, isSize, lean, measure, minus, pieces, pointsOf, sweep, unit, along, nearestOn, type Drawing, type Rule, type XY } from "@/sketch/model";
import { alike, outline, pathOf, toProfile, type Command, type Outline } from "@/sketch/outline";
import { addEdges, clean, faceAt, frameOf, lay, placeOf, specOf, tidy, planeOf, planeOn, turned, type PlaneSpec } from "@/sketch/place";
import { snap, under, type Snap, type SnapFrom } from "@/sketch/snap";
import type { Svg } from "@/sketch/svg";
import { freedom, solve, withRule, withValue, type Freedom } from "@/sketch/solve";
import { prefs } from "@/ui/prefs";
import { NO_EDGES, scanned } from "@/ui/scan";
import { FINGER, small } from "@/ui/small";
import { Store } from "@/ui/store";
import { studio, type Pick } from "@/ui/studio";
import { under as pictures, type Under } from "@/ui/under";
import { formatLength } from "@/ui/units";
import { transformOf } from "@/view/BodyView";
import type { Pull } from "@/view/Arrow";
import type { Dim } from "@/view/Dims";
import type { Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { directionOf } from "@/view/resize";
import type { SheetScene } from "@/view/Sheet";
import { drawnDims, drawnScene } from "./sketchScene";
import { inPieces, Tool, type Edit, type Field, type Key } from "./Tool";

export type Doing = DrawId | "select" | "size" | "trim" | "extend" | "offset" | "round" | "mirror" | "scale" | "centre";
/** What the drawing is made into. A loft goes on to a second outline, and a sweep takes one along the line that was drawn. */
export type Way = "pull" | "turn" | "loft" | "sweep";
type Kept = Drawing & { flips?: XY[]; plane?: PlaneSpec; axis?: string; through?: boolean; side?: Record<string, unknown>; second?: Drawing & { flips?: XY[] }; face?: End };
/** The outline a loft ends in, as the service takes it. */
type End = { plane: PlaneSpec; profile: Command[] };
type Step = { drawing: Drawing; flips: XY[] };
/** The boxes beside the pointer, or beside a size that is being typed. */
type Asking = { fields: Entry[]; typed: Typed; at: XY | null; name: string };

const REACH = 8, STILL = 5, TWICE = 350, REST = 300; // CSS pixels, CSS pixels, ms, ms
const KEYS: Record<string, Doing> = { V: "select", L: "line", R: "rectangle", C: "circle", A: "arc", S: "slot", P: "polygon", B: "spline", D: "size", T: "trim", E: "extend", O: "offset", F: "round", M: "mirror", W: "middle", K: "circle3", G: "tangent", N: "ellipse", I: "point" };
const PROMPTS: Partial<Record<Doing, string>> = {
  select: "Drag a point or a line to move it. Click a line and type its length, or Shift-click two things to tie them together",
  size: "Click a line, a circle or an arc, then type its size. Or click two things for the distance between them",
  trim: "Click the part of a line that should go",
  extend: "Click a line near the end that should grow to the next line",
  offset: "Click an outline to repeat it at a distance",
  round: "Click a corner to round it",
  scale: "Click one end of something in the picture whose length you know",
  centre: "Click the place in the picture that belongs in the middle of the sheet",
};

/** The plane that a pull ends at. The side its normal points to stays. */
type Until = { origin: Vec3; normal: Vec3 };
/** What the numbers of the second outline start as. */
const SIDE = { end: "same", part: 50, bar: "round", across: 10, wall: 2, wide: 20, high: 10, x: 0, y: 0, ruled: false, corner: "sharp" };
const circle = (x: number, y: number, r: number): Command[] => [["L", x + r, y], ["A", x, y + r, x - r, y], ["A", x, y - r, x + r, y]];
const box = (x: number, y: number, w: number, h: number): Command[] => [["L", x - w / 2, y - h / 2], ["L", x + w / 2, y - h / 2], ["L", x + w / 2, y + h / 2], ["L", x - w / 2, y + h / 2]];

export class Sketch extends Tool {
  readonly id: string;
  readonly title: string;
  most = 1;
  phase: "place" | "draw" | "raise" = "place";
  drawing: Drawing;
  flips: XY[] = [];
  picked: string[] = [];
  doing: Doing = "rectangle";
  options = { middle: false, sides: 6, helper: false };
  /** Follows the pointer, so only the boxes themselves listen to it. */
  readonly asking = new Store<Asking>({ fields: [], typed: {}, at: null, name: "" });
  private plane: PlaneSpec | null = null;
  private frame = new THREE.Matrix4(); // from the sheet to the body, or to the world for a new one
  private face: string | null = null;
  private body: string | null = null;
  private other = false; // an earlier step that cuts outwards, or adds inwards
  private spots: Snap[] = [];
  private last: { curve: string; point: string } | null = null; // where the chain of lines goes on
  private hover: { at: XY; snap: Snap | null; over: string | null } | null = null;
  private hold: string | null = null; // the outline that is repeated at a distance
  private sizing: { picks: string[]; rule: Rule; id?: string } | null = null;
  private past: Step[] = [];
  private future: Step[] = [];
  private lastPress = { at: 0, x: 0, y: 0 };
  private seen: { drawing: Drawing; flips: XY[]; outline: Outline; free: Freedom } | null = null;
  /** The shape whose numbers are in the panel of a phone, and the drawing without it. */
  laying: { shape: Laid; base: Drawing } | null = null;
  private lastRound = 3;
  private straight = false; // saved from the drawing itself
  private stood: { eye: THREE.Vector3; at: THREE.Vector3 } | null = null; // where the view was before it turned to the sheet
  private stopDrag: (() => void) | null = null;
  /** A finger lies on the sheet: what it hides is shown beside it, and it may miss by more. */
  finger: { x: number; y: number } | null = null;
  private byFinger = false;
  /** The shape stands as the finger left it, and its sizes can still be set. The next thing that is done keeps it. */
  loose = false;
  private takeBack: (() => void) | null = null; // when a second finger comes down

  private second: Step | null = null; // the other outline of a loft or a sweep, when it is drawn too
  private main: (Step & { past: Step[]; future: Step[]; frame: THREE.Matrix4 }) | null = null; // the first drawing, while the second one is on the sheet
  private end: End | null = null; // the face a loft ends on
  private ends: XY[] = []; // the first place of a length in the picture
  picture: Under | null = null;

  constructor(edit: Edit | null = null, way: Way = edit?.feature.type === "loft" || edit?.feature.type === "sweep" ? edit.feature.type : "pull") {
    super({ amount: way === "loft" ? 20 : 10, how: way, through: false, cut: false, angle: 360, ...SIDE }, edit);
    this.id = way === "loft" || way === "sweep" ? way : "sketch";
    this.title = way === "loft" ? "Loft" : way === "sweep" ? "Sweep" : "Sketch";
    this.drawing = clean(null, null, this.frame);
    if (edit) this.reopen(edit);
  }

  /** Whether what a step is built from is what was drawn here. An agent may have changed it since, or made it without a drawing. */
  static knows({ type, params }: Feature) {
    const kept = params._drawing as Kept | undefined;
    if (type === "sketch") return true;
    if (!kept?.side) return false;
    const first = type === "loft" ? (params.sections as End[])[0].profile : (params.path as End).profile, line = pathOf(kept);
    return alike(first, type === "loft" ? outline(kept, kept.flips).loops.map((loop) => toProfile(loop))[0] : line && toProfile(line.line, !line.closed));
  }

  private reopen(edit: Edit) {
    if (edit.feature.type !== "sketch") return this.reopenTwo(edit);
    const { feature, body } = edit, { params } = feature, kept = params._drawing as Kept | undefined, view = studio.views.get(body) ?? null, revolved = params.op === "revolve";
    this.body = body;
    this.frame = placeOf(feature);
    this.plane = revolved ? specOf(this.frame) : planeOf(feature);
    this.face = view && faceAt(view, this.frame);
    const profiles = (params.profiles ?? [params.profile]) as unknown[];
    let drawing = kept ? copy({ points: kept.points, curves: kept.curves, rules: kept.rules, next: kept.next }) : null;
    this.flips = kept?.flips ?? [];
    // An agent may have changed the outline since: then what is built is right and the drawing is made again from it.
    if (drawing && !revolved && !alike(outline(drawing, this.flips).loops.map((loop) => toProfile(loop)), profiles)) { drawing = null; this.flips = []; }
    this.drawing = drawing ?? fromProfiles(clean(null, null, this.frame), profiles);
    if (view && this.face && !this.first) addEdges(this.drawing, view, this.face, this.frame);
    const amount = Number(params.amount ?? 10), cut = feature.mode === "cut";
    this.other = !revolved && cut === amount > 0;
    this.axis = kept?.axis ?? "ay";
    this.state.set({ values: { amount: kept?.through ? -Math.min(10, Math.abs(amount)) : amount, how: revolved ? "turn" : "pull", until: params.until ?? null, through: Boolean(kept?.through), cut, angle: Number(params.angle ?? 360) } });
    this.phase = "draw";
    this.doing = "select";
    if (edit.again) this.phase = "place";
  }

  /** A loft or a sweep again, with both of its outlines. */
  private reopenTwo({ feature, body, again }: Edit) {
    const { params } = feature, kept = params._drawing as Kept, view = studio.views.get(body) ?? null, bare = (one: Drawing) => copy({ points: one.points, curves: one.curves, rules: one.rules, next: one.next });
    this.body = body;
    this.frame = placeOf(feature);
    this.plane = specOf(this.frame);
    this.face = view && faceAt(view, this.frame);
    this.flips = kept.flips ?? [];
    this.drawing = bare(kept);
    this.second = kept.second ? { drawing: bare(kept.second), flips: kept.second.flips ?? [] } : null;
    this.end = kept.face ?? null;
    if (view && this.face && !this.first) addEdges(this.drawing, view, this.face, this.frame);
    const cut = feature.mode === "cut", amount = Number(kept.side?.amount ?? 20);
    this.other = feature.type === "loft" && cut === amount > 0;
    this.state.set({ values: { ...this.state.get().values, ...kept.side, ...(feature.type === "loft" ? { ruled: params.ruled } : { corner: params.corner }), amount, how: feature.type, cut } });
    this.phase = again ? "place" : "draw";
    this.doing = "select";
  }

  start() {
    super.start();
    if (this.edit?.again) return;
    if (this.edit) return this.begin();
    const pick = this.state.get().picks[0];
    if (pick?.kind === "face") return this.onFace(pick);
    if (!studio.views.size || studio.ui.get().plane) this.onGround();
  }
  stop() {
    this.stopDrag?.();
    super.stop();
    const { stage } = studio;
    if (this.stood && (this.phase === "draw" || this.straight)) stage?.moveCamera(this.stood.eye, this.stood.at, true); // the view is as it was before
  }

  // ---- where the sheet lies ----

  /** The workplane, when it lies on a side that is no flat face any more, or never was one. */
  private laid: THREE.Matrix4 | null = null;
  onGround() {
    const { plane } = studio.ui.get(), view = plane && studio.views.get(plane.body), face = view && faceAt(view, frameOf(plane.plane)), pick: Pick | null = face ? { body: view.id, kind: "face", id: face } : null;
    if (pick && this.takes(pick)) return this.onFace(pick); // what is drawn there belongs to the part it lies on
    this.laid = plane && studio.ground;
    this.plane = { origin: [0, 0, 0], normal: [0, 0, 1], xdir: [1, 0, 0] };
    this.frame = frameOf(this.plane);
    this.drawing = clean(null, null, this.frame);
    this.begin();
  }
  private onFace(pick: Pick) {
    const view = studio.views.get(pick.body), plane = view && pick.kind === "face" ? planeOn(view, pick.id) : null;
    if (!view || !plane || pick.kind !== "face") return;
    this.body = pick.body;
    this.face = pick.id;
    this.plane = plane;
    this.frame = frameOf(plane);
    if (this.edit) addEdges(this.drawing, view, pick.id, this.frame); // the same drawing, on another face
    else this.drawing = clean(view, pick.id, this.frame);
    this.begin();
  }
  private begin() {
    const { stage } = studio;
    if (stage) this.stood = { eye: stage.camera.position.clone(), at: stage.controls.target.clone() };
    this.phase = "draw";
    this.picture = pictures.of(this.frame);
    if (this.way === "sweep" && this.empty) this.doing = "line";
    else if (small.get().on && (small.get().numbers || !this.empty)) this.doing = "select"; // by numbers a shape is tapped and its sizes are typed
    this.most = 0;
    this.state.set({ picks: [], problem: null, refused: false });
    this.light();
    this.look();
    this.touch();
    this.modeChanged();
    if (this.waits) this.trace(this.waits);
  }

  private waits: Svg | null = null;
  /** Lay a drawing from a file on the sheet, with its width open to be typed. */
  trace(svg: Svg) {
    if (this.phase === "place") { this.waits = svg; return; } // first where the sheet lies
    if (this.phase === "raise") this.back();
    this.waits = null;
    this.finish();
    const edges = Object.entries(this.drawing.curves).filter(([id, curve]) => curve.fixed && !isAxis(id)).flatMap(([, curve]) => pieces(this.drawing, curve).flatMap((piece) => [0, 0.25, 0.5, 0.75, 1].map((t) => along(piece, t)))), wide = (way: "x" | "y") => Math.max(...edges.map((at) => at[way])) - Math.min(...edges.map((at) => at[way]));
    // Its own size when it says one. A size in pixels says nothing, so that one is made to fit.
    const room = edges.length ? 0.8 * Math.min(wide("x"), wide("y") / svg.high) : 100 / Math.max(1, svg.high), width = Math.round((svg.sure ? svg.width : Math.min(svg.width, room)) * 100) / 100 || svg.width;
    const next = copy(this.drawing), a = addPoint(next, { x: -width / 2, y: 0 }), b = addPoint(next, { x: width / 2, y: 0 }), id = addCurve(next, { kind: "traced", a, b, paths: svg.paths }), rule = addRule(next, "distance", [a, b], width);
    addRule(next, "level", [a, b]);
    this.doing = "select";
    this.put(next);
    this.hover = { at: { x: 0, y: (-width * svg.high) / 2 }, snap: null, over: null }; // the box for its width opens under it
    this.look();
    this.ask([id], next.rules[rule], rule);
    if (svg.note) studio.setNudge(`${svg.note}.`);
  }

  get world() {
    const view = this.body ? studio.views.get(this.body) : null;
    return view ? view.group.matrix.clone().multiply(this.frame) : this.laid ? this.laid.clone().multiply(this.frame) : this.frame.clone();
  }

  /** Turn the view straight at the sheet. */
  look(close = false) {
    const { stage } = studio, world = this.world, box = this.reachOf(world, close), normal = new THREE.Vector3(0, 0, 1).transformDirection(world);
    if (Math.abs(normal.z) > 0.9999) normal.y -= 1e-4; // straight down the camera has no way up of its own
    stage?.frame(box, { direction: normal, fill: 0.78 });
  }
  /** Everything on the sheet, or a hand's breadth of an empty one. `close` is what is drawn and nothing else. */
  private reachOf(world: THREE.Matrix4, close = false) {
    const box = new THREE.Box3(), add = (at: XY) => box.expandByPoint(new THREE.Vector3(at.x, at.y, 0).applyMatrix4(world));
    for (const [id, curve] of Object.entries(this.drawing.curves)) if (!isAxis(id)) for (const piece of pieces(this.drawing, curve)) for (const t of [0, 0.25, 0.5, 0.75, 1]) add(along(piece, t));
    // On the workplane the other bodies are something to draw beside.
    const others = this.body || close ? null : studio.stage?.contentBox().applyMatrix4(world.clone().invert());
    if (others && studio.views.size) for (const { x, y } of [others.min, others.max]) add({ x, y });
    if (box.isEmpty() || !this.body && !close) { add({ x: -50, y: -35 }); add({ x: 50, y: 35 }); }
    // Room for the sizes beside it.
    const size = box.getSize(new THREE.Vector3()).length() * 0.06;
    return box.expandByScalar(size);
  }
  /** A typed length may reach past the edge of the view. Whoever stands close to one corner stays there. */
  private inSight(change: () => void) {
    const all = () => !!studio.stage?.inView(this.reachOf(this.world, true)), seen = all() || !Object.keys(this.drawing.curves).some((id) => !isAxis(id));
    change();
    if (seen && !all()) this.look();
  }
  /** Turn the view aside, so that the pull can be seen. */
  private aside() {
    const { stage } = studio, world = this.world, way = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z).transformDirection(world);
    if (!stage) return;
    const box = this.body ? stage.contentBox() : new THREE.Box3(), line = this.turning ? this.drawing.curves[this.axis] : null;
    if (line?.kind === "line") {
      const a = this.drawing.points[line.a], spin = new THREE.Vector3().subVectors(new THREE.Vector3(this.drawing.points[line.b].x, this.drawing.points[line.b].y, 0), new THREE.Vector3(a.x, a.y, 0)).normalize(), base = new THREE.Vector3(a.x, a.y, 0);
      for (const region of this.outline.regions) for (const piece of region.outer) for (const t of [0, 0.5]) for (const turn of [0, 1, 2, 3]) { const { x, y } = along(piece, t); box.expandByPoint(new THREE.Vector3(x, y, 0).sub(base).applyAxisAngle(spin, (turn * Math.PI) / 2).add(base).applyMatrix4(world)); }
    } else if (this.way === "sweep") for (const piece of this.path?.line ?? []) for (const t of [0, 0.5, 1]) { const at = along(piece, t); box.expandByPoint(new THREE.Vector3(at.x, at.y, 0).applyMatrix4(world)); }
    else for (const region of this.outline.regions) for (const piece of region.outer) for (const high of [0, this.number("amount")]) for (const t of [0, 0.5]) { const at = along(piece, t); box.expandByPoint(new THREE.Vector3(at.x, at.y, high).applyMatrix4(world)); }
    const direction = way(0.45, -0.75, 0.75);
    if (direction.z < 0.25) direction.z = 0.45;
    stage.frame(box, { direction });
  }

  // ---- what it says about itself ----

  prompt() {
    if (this.phase === "place") return this.edit ? "Click the flat face it should be on now" : "Click a flat face to draw on, or the workplane";
    if (this.phase === "raise" && this.way === "loft") return this.state.get().values.end === "face" && !this.end ? "Click the flat face it should end on" : this.state.get().values.end === "own" && !this.second ? "Draw the outline at the other end" : "Pull the arrow, or type how far, and choose what it ends in";
    if (this.phase === "raise" && this.way === "sweep") return this.state.get().values.bar === "own" && !this.second ? "Draw the outline that goes along the line" : "Choose what goes along the line, and type its size";
    if (this.phase === "raise" && this.aims) return "Click the side it should go up to";
    if (this.phase === "raise" && this.stopsAt) return "It ends at the side you clicked. Pull the arrow to end it square";
    if (this.phase === "raise") return this.turning ? "Click the line it turns round, or type an angle" : `Pull the arrow, or type how far.${this.body ? " Out adds, in cuts." : ""} Click an area to leave it out`;
    const { doing } = this;
    if (this.laying) return "Type its sizes, and how far it is from two edges";
    if (this.finger) return "Lift the finger where it should be";
    if (this.loose) return "Tap the number to type a size, turn the dial, or go on drawing";
    if (FINGER > 1 && doing in KITS && KITS[doing as DrawId].clicks > 1 && !this.going) return doing === "spline" ? "Touch each place the curve runs through" : "Drag with a finger. Rest it first to aim the start";
    if (doing === "select" && this.sizing) return "Type its size and press Enter";
    if (doing === "select" && small.get().on && small.get().numbers && this.empty) return "Tap a shape, then type its sizes";
    if (doing === "mirror") return this.picked.some((id) => this.drawing.curves[id]) && this.ready ? "Now click the line to mirror about: an axis, an edge or a line you drew" : "Click what should be mirrored, then press Enter";
    if (doing === "scale" && this.ends.length) return this.sizing || this.asking.get().fields.length ? "Type how long that is, and press Enter" : "Click the other end of it";
    if (this.way === "sweep" && !this.main && this.empty && doing === "line") return "Click where the line starts that the outline should follow";
    if (doing === "offset" && this.hold) return "Click how far away it should be, on either side, or type the distance";
    if (doing === "size" && this.sizing) return "Type the size and press Enter, or click a second thing for the distance to it";
    return doing in KITS ? KITS[doing as DrawId].prompts[Math.min(this.clicks, KITS[doing as DrawId].prompts.length - 1)] : PROMPTS[doing] as string;
  }
  /** In the middle of a shape. */
  get going() { return this.spots.length > 0 || this.last !== null; }
  private get clicks() { return this.doing === "line" && this.last ? 1 : this.spots.length; }
  private ready = false; // what to mirror has been picked
  axis = "ay"; // the line it turns round
  get way() { return this.state.get().values.how as Way; }
  get turning() { return this.way === "turn"; }
  /** While the second outline is drawn. */
  get onSecond() { return this.main !== null; }
  /** The drawing as one line to follow. */
  get path() { return pathOf(this.drawing); }
  /** Whether what is drawn is enough to go on. */
  get enough() { return this.loose || (this.way === "sweep" && !this.main ? this.path !== null : this.outline.loops.length > 0); }

  get outline(): Outline { return this.worked().outline; }
  get free(): Freedom { return this.worked().free; }
  /** Worked out once for every state of the drawing. */
  private worked() {
    if (this.seen?.drawing !== this.drawing || this.seen.flips !== this.flips) this.seen = { drawing: this.drawing, flips: this.flips, outline: outline(this.drawing, this.flips), free: freedom(this.drawing) };
    return this.seen;
  }
  get empty() { return !Object.values(this.drawing.curves).some((curve) => !curve.fixed); }

  /** "2 sizes missing", or that everything is set. */
  status() {
    const { left } = this.free;
    return this.empty ? "Nothing drawn yet" : left ? `${left} size${left === 1 ? "" : "s"} missing` : "Every size is set";
  }

  fields(): Field[] {
    if (this.phase !== "raise") return [];
    const ways = [{ value: "pull", label: "Pull" }, { value: "turn", label: "Turn" }, { value: "loft", label: "Loft" }, { value: "sweep", label: "Sweep" }];
    const how: Field = { key: "how", label: "Make it by", kind: "choice", value: "pull", options: this.edit ? ways.slice(0, 2) : ways.filter(({ value }) => (value === "sweep" ? this.path : this.outline.loops.length)) };
    const cut: Field = { key: "cut", label: "Does", kind: "choice", value: "add", options: [{ value: "add", label: "Add" }, { value: "cut", label: "Cut" }], near: true };
    if (this.turning) return [{ key: "angle", label: "Angle", kind: "angle", value: 360, min: 1, max: 360, near: true }, ...(this.body && !this.first ? [cut] : []), how];
    const deep: Field = { key: "amount", label: this.cuts ? "Depth" : "Height", kind: "length", value: 10, near: true };
    if (this.way === "loft" || this.way === "sweep") {
      const { end, bar } = this.state.get().values, last = this.edit ? [] : [how], does = this.body && !this.first ? [cut] : [], size = (key: string, label: string): Field => ({ key, label, kind: "length", value: 10, min: 0.01, near: true });
      if (this.way === "sweep") return [
        { key: "bar", label: "What goes along it", kind: "choice", value: "round", options: [{ value: "round", label: "Round bar" }, { value: "tube", label: "Tube" }, { value: "box", label: "Rectangle" }, { value: "own", label: "An outline I draw" }], near: true },
        ...(bar === "round" || bar === "tube" ? [size("across", "Diameter")] : []), ...(bar === "tube" ? [size("wall", "Wall")] : []), ...(bar === "box" ? [size("wide", "Width"), size("high", "Height")] : []), ...does,
        { key: "corner", label: "Corners", kind: "choice", value: "sharp", options: [{ value: "sharp", label: "Sharp" }, { value: "round", label: "Round" }] }, ...last];
      const placed: Field[] = end === "own" || end === "face" ? [] : [{ key: "x", label: "Moved right", kind: "length", value: 0 }, { key: "y", label: "Moved up", kind: "length", value: 0 }];
      return [...(end === "face" ? [] : [deep]),
        { key: "end", label: "Ends in", kind: "choice", value: "same", options: [{ value: "same", label: "The same, smaller or larger" }, { value: "round", label: "Circle" }, { value: "box", label: "Rectangle" }, { value: "own", label: "An outline I draw" }, { value: "face", label: "A face I click" }], near: true },
        ...(end === "same" ? [{ key: "part", label: "Percent of the first", kind: "number", value: 50, min: 1, max: 1000, near: true } as Field] : end === "round" ? [size("across", "Diameter")] : end === "box" ? [size("wide", "Width"), size("high", "Length")] : []), ...does, ...placed,
        { key: "ruled", label: "Straight sides", kind: "switch", value: 0 }, ...last];
    }
    return [...((this.cuts && this.state.get().values.through) || this.stopsAt ? [] : [deep]), ...(this.body && !this.first ? [cut] : []), ...(this.cuts ? [{ key: "through", label: "Goes through", kind: "switch", value: 0, near: true } as Field] : []), how];
  }
  /** True for the shape a body begins with, which has nothing to cut. */
  private get first() { return Boolean(this.edit && studio.session?.body(this.edit.body)?.features?.[0]?.id === this.edit.feature.id); }
  get cuts() { return !this.first && Boolean(this.body) && (this.turning || this.way === "sweep" ? this.state.get().values.cut === true : (this.number("amount") < 0) !== this.other); }

  value(param: Field) {
    if (param.key === "cut") return this.cuts ? "cut" : "add";
    if (param.key === "amount" && this.cuts) return Math.abs(this.number("amount"));
    if (param.key === "through") return this.state.get().values.through ? 1 : 0;
    return super.value(param);
  }
  setValue(param: Field, value: number | string | boolean) {
    const amount = this.number("amount");
    if (param.key === "cut") { const cut = value === "cut"; return this.setValues(this.turning || this.way === "sweep" ? { cut } : cut === this.cuts ? {} : { amount: -amount || 10, through: false }); }
    if (param.key === "through") return this.setValues({ through: Boolean(value) });
    if (param.key === "amount" && this.cuts) return this.setValues({ amount: Math.sign(amount) * Number(value) });
    super.setValue(param, value);
  }
  setValues(values: Record<string, unknown>) {
    super.setValues("amount" in values || values.through || values.how ? { until: null, ...values } : values);
    if (values.how) this.aside();
    this.modeChanged();
  }
  // ---- up to a side ----

  /** The next click says at which side it ends. */
  private aims = false;
  private get stopsAt() { return this.state.get().values.until as Until | null | undefined; }
  /** The place the plane of the step is given in: the part's own, or that of a body that is still to come. */
  private get given() { const own = this.world.multiply(this.frame.clone().invert()); return this.edit && !this.edit.again && !this.drawnTurned ? own.multiply(directionOf(this.edit.feature)) : own; }
  /** Level with a side that lies square to the pull, and otherwise cut off along it. */
  private endAt(pick: Pick) {
    const view = studio.views.get(pick.body), face = pick.kind === "face" ? view?.face(pick.id) : undefined;
    if (!view || !face?.normal) return;
    const { world } = this, way = new THREE.Vector3().setFromMatrixColumn(world, 2), base = new THREE.Vector3().setFromMatrixPosition(world), at = new THREE.Vector3(...face.center).applyMatrix4(view.group.matrix), normal = new THREE.Vector3(...face.normal).transformDirection(view.group.matrix), lean = normal.dot(way);
    // How far each corner of what is drawn has to go.
    const far = this.outline.loops.flatMap((loop) => loop.flatMap((piece) => [0, 0.5].map((t) => { const { x, y } = along(piece, t); return at.clone().sub(new THREE.Vector3(x, y, 0).applyMatrix4(world)).dot(normal) / lean; })));
    if (Math.abs(lean) < 0.02 || !far.length || (Math.min(...far) < 1e-4 && Math.max(...far) > -1e-4)) return studio.setNudge("The pull does not reach that side. Click one above or below the drawing");
    this.aims = false;
    const back = far[0] < 0;
    if (Math.abs(lean) > 0.99999) return this.setValues({ amount: Math.round(at.sub(base).dot(way) * 1e6) / 1e6, through: false });
    const into = this.given.invert(), stays = normal.multiplyScalar(lean > 0 !== back ? -1 : 1).transformDirection(into);
    this.setValues({ amount: (back ? -1 : 1) * Math.max(1000, Math.ceil(2 * Math.max(...far.map(Math.abs)))), through: false, until: { origin: tidy(at.applyMatrix4(into)), normal: tidy(stays) } });
  }

  keys(): Key[] {
    if (this.phase === "raise" && this.way === "pull") return studio.views.size > (this.first ? 1 : 0) ? [{ label: this.aims || this.stopsAt ? "Type How Far" : "Up to a Side", on: this.aims, press: () => {
      if (this.stopsAt) this.setValues({ amount: 10 * Math.sign(this.number("amount")) }); else { this.aims = !this.aims; this.modeChanged(); }
      this.touch();
    } }] : [];
    if (this.phase === "place" && !this.edit) return [{ label: "Draw on the workplane", press: () => this.onGround() }];
    if (this.phase !== "raise") return [];
    const { end, bar } = this.state.get().values, own = this.way === "loft" ? end === "own" : this.way === "sweep" && bar === "own";
    return own ? [{ label: this.second ? "Change the Outline" : "Draw the Outline", press: () => this.drawSecond() }] : this.way === "loft" && end === "face" && this.end ? [{ label: "Another Face", press: () => { this.end = null; this.touch(); } }] : [];
  }

  // ---- the second outline ----

  /** From the first sheet to the one the second outline lies on. */
  private secondFrame(): THREE.Matrix4 | null {
    if (this.way === "loft") return new THREE.Matrix4().makeTranslation(0, 0, this.number("amount"));
    const { path } = this;
    if (!path) return null;
    const at = along(path.line[0], 0), way = heading(path.line[0], 0), z = new THREE.Vector3(way.x, way.y, 0), x = new THREE.Vector3(-way.y, way.x, 0);
    return new THREE.Matrix4().makeBasis(x, new THREE.Vector3(0, 0, 1), z).setPosition(at.x, at.y, 0); // up on it is out of the first sheet
  }
  drawSecond() {
    const at = this.secondFrame();
    if (!at) return;
    const { drawing, flips, past, future, frame, second } = this;
    this.main = { drawing, flips, past, future, frame };
    this.frame = frame.clone().multiply(at);
    this.drawing = second?.drawing ?? clean(null, null, this.frame);
    if (this.way === "loft") lay(drawing, this.drawing);
    this.flips = second?.flips ?? [];
    this.past = [];
    this.future = [];
    this.phase = "draw";
    this.doing = second || (small.get().on && small.get().numbers) ? "select" : "rectangle";
    this.look();
    this.touch();
    this.modeChanged();
  }
  /** Back to the first drawing, with the second or without it. */
  leaveSecond(keep: boolean) {
    if (!this.main) return;
    this.finish();
    if (keep) this.second = { drawing: lean(this.drawing), flips: this.flips };
    const { drawing, flips, past, future, frame } = this.main;
    Object.assign(this, { drawing, flips, past, future, frame, main: null, picked: [], laying: null, phase: "raise" });
    this.aside();
    this.touch();
    this.modeChanged();
  }
  /** The middle of the first outline. */
  private middle() {
    const all = new THREE.Box2();
    for (const piece of this.outline.loops[0] ?? []) for (const t of [0, 0.25, 0.5, 0.75, 1]) { const { x, y } = along(piece, t); all.expandByPoint(new THREE.Vector2(x, y)); }
    return all.getCenter(new THREE.Vector2());
  }
  /** What a loft ends in, or null while it is not known. */
  private far(): End | null {
    const { end } = this.state.get().values, height = this.number("amount"), plane: PlaneSpec = { origin: [0, 0, height], normal: [0, 0, 1], xdir: [1, 0, 0] };
    if (end === "face") return this.end;
    if (!height) return null;
    if (end === "own") { const loops = this.second && outline(this.second.drawing, this.second.flips).loops; return loops?.length ? { plane, profile: toProfile(loops[0]) } : null; }
    const c = this.middle(), x = c.x + this.number("x"), y = c.y + this.number("y"), by = this.number("part") / 100;
    if (end === "round") return this.number("across") > 0 ? { plane, profile: circle(x, y, this.number("across") / 2) } : null;
    if (end === "box") return this.number("wide") > 0 && this.number("high") > 0 ? { plane, profile: box(x, y, this.number("wide"), this.number("high")) } : null;
    const at = (value: number, i: number) => (i % 2 ? y + (value - c.y) * by : x + (value - c.x) * by);
    return by > 0 ? { plane, profile: toProfile(this.outline.loops[0]).map(([tag, ...numbers]) => [tag, ...numbers.map(at)] as Command) } : null;
  }
  /** The outlines that go along the line, or null while they are not known. */
  private bar(): Command[][] | null {
    const { bar } = this.state.get().values, across = this.number("across"), wall = this.number("wall");
    if (bar === "own") { const loops = this.second && outline(this.second.drawing, this.second.flips).loops; return loops?.length ? loops.map((loop) => toProfile(loop)) : null; }
    if (bar === "box") return this.number("wide") > 0 && this.number("high") > 0 ? [box(0, 0, this.number("wide"), this.number("high"))] : null;
    if (!(across > 0) || (bar === "tube" && !(wall > 0 && 2 * wall < across))) return null;
    return [circle(0, 0, across / 2), ...(bar === "tube" ? [circle(0, 0, across / 2 - wall)] : [])];
  }
  /** The params of a loft or a sweep, in the sheet's own directions: the step's move puts it where the sheet lies. */
  private two(kept: Kept): Record<string, unknown> | null {
    const { values } = this.state.get(), { second } = this;
    const _drawing: Kept = { ...kept, side: Object.fromEntries(["amount", ...Object.keys(SIDE)].map((key) => [key, values[key]])), ...(second && (values.end === "own" || values.bar === "own") ? { second: { ...lean(second.drawing), flips: second.flips } } : {}), ...(this.end && values.end === "face" ? { face: this.end } : {}) };
    if (this.way === "loft") {
      const far = this.far(), { loops } = this.outline;
      return far && loops.length ? { sections: [{ plane: "XY", ...(loops.length > 1 ? { profiles: loops.map((loop) => toProfile(loop)) } : { profile: toProfile(loops[0]) }) }, far], ruled: Boolean(values.ruled), _drawing } : null;
    }
    const { path } = this, profiles = this.bar(), at = this.secondFrame();
    return path && profiles && at ? { profile: { plane: specOf(at), profiles }, path: { plane: "XY", profile: toProfile(path.line, !path.closed), ...(path.closed ? { closed: true } : {}) }, corner: values.corner, _drawing } : null;
  }

  // ---- what OK sends ----

  op(): Op | null {
    if (this.phase !== "raise" || !this.plane) return null;
    if (this.way === "loft" || this.way === "sweep") {
      const params = this.two({ ...lean(this.drawing), ...(this.flips.length ? { flips: this.flips } : {}) }), mode = this.cuts ? "cut" : "add", { pos, rot: [x, y, z] } = transformOf(this.frame), transform = { pos, rot: { x, y, z } };
      if (!params) return null;
      if (this.edit) return studio.featureOp(this.edit.body, this.edit.feature, { params, ...(this.edit.again ? { transform } : {}), ...(this.first ? {} : { mode }) }, `Changed a ${this.way}`);
      const feature = { type: this.way, params, ...(this.body ? { transform } : {}) };
      return this.body ? { op: "feature.add", body: this.body, args: { ...feature, mode }, label: this.said() } : { op: "body.add", args: { name: this.way === "loft" ? "Lofted part" : "Swept part", feature, ...this.stands() }, label: this.said() };
    }
    const { loops } = this.outline;
    if (!loops.length) return null;
    const kept: Kept = { ...lean(this.drawing), ...(this.flips.length ? { flips: this.flips } : {}) }, mode = this.cuts ? "cut" : "add";
    let params: Record<string, unknown>, transform: Feature["transform"] | undefined;
    if (this.turning) {
      const angle = this.number("angle");
      if (!(angle > 0) || !this.drawing.curves[this.axis]) return null;
      const about = turned(this.drawing, this.axis, this.frame);
      const flat = loops.map((loop) => loop.map((piece) => (piece.kind === "line" ? { kind: "line" as const, a: about.local(piece.a), b: about.local(piece.b) } : moved(piece, about.local))));
      params = { op: "revolve", plane: "XZ", angle, profiles: flat.map((loop) => toProfile(loop)), _drawing: { ...kept, plane: specOf(this.frame), axis: this.axis } };
      transform = about.transform;
    } else {
      const amount = this.through(this.number("amount"));
      if (!amount) return null;
      params = { op: "extrude", plane: this.edit && !this.drawnTurned && !this.edit.again ? this.edit.feature.params.plane ?? "XY" : this.body ? this.plane : "XY", amount, profiles: loops.map((loop) => toProfile(loop)), ...(this.stopsAt ? { until: this.stopsAt } : this.edit?.feature.params.until ? { until: null } : {}), _drawing: { ...kept, ...(this.cuts && this.state.get().values.through ? { through: true } : {}) } };
      if (this.edit && (this.drawnTurned || this.edit.again)) transform = { pos: [0, 0, 0], rot: { x: 0, y: 0, z: 0 } };
    }
    if (this.edit) {
      const { profile } = this.edit.feature.params;
      return studio.featureOp(this.edit.body, this.edit.feature, { params: { ...params, ...(profile ? { profile: null } : {}) }, ...(transform ? { transform } : {}), ...(this.first ? {} : { mode }) }, "Changed a sketch");
    }
    const feature = { type: "sketch", params, ...(transform ? { transform } : {}) };
    if (this.body) return { op: "feature.add", body: this.body, args: { ...feature, mode }, label: this.said() };
    return { op: "body.add", args: { name: "Drawn part", feature, ...this.stands() }, label: this.said() };
  }
  /** Where a new body goes that was drawn on a workplane somewhere else than on the ground. */
  private stands() { return this.laid ? { transform: transformOf(this.laid) } : {}; }
  private get drawnTurned() { return this.edit?.feature.params.op === "revolve"; }
  private through(amount: number) {
    if (!this.cuts || !this.state.get().values.through) return amount;
    const view = studio.views.get(this.body as string);
    return (Math.sign(amount) || -1) * Math.max(1000, Math.ceil(2 * (view?.localBox.getSize(new THREE.Vector3()).length() ?? 0))); // far enough for a part that is made thicker later
  }
  private said() {
    if (this.way === "loft") return this.cuts ? "Cut a loft out" : "Made a loft between two outlines";
    if (this.way === "sweep") return this.cuts ? "Cut along a line" : "Took an outline along a line";
    if (this.turning) return this.cuts ? "Cut a turned sketch out" : "Turned a sketch round";
    if (this.stopsAt) return `${this.cuts ? "Cut a sketch" : "Pulled a sketch"} up to a side`;
    const far = formatLength(Math.abs(this.number("amount")));
    return this.cuts ? (this.state.get().values.through ? "Cut a sketch right through" : `Cut a sketch ${far} deep`) : `Pulled a sketch ${far}`;
  }

  /** From drawing to pulling, and from there into the document. */
  async ok() {
    if (this.phase === "place") return studio.setNudge(this.prompt());
    if (this.phase === "raise") return super.ok();
    if (this.asking.get().fields.length && Object.keys(this.asking.get().typed).length) return this.enter();
    if (this.doing === "mirror" && !this.ready && this.picked.length) { this.ready = true; return this.touch(); }
    if (this.spots.length || this.last) return this.finish();
    if (!this.enough) return studio.setNudge(this.lacks());
    if (!this.edit || this.main) return this.raise();
    // Saved without a look at the height, so without turning the view.
    this.finish();
    this.phase = "raise";
    this.straight = true;
    await super.ok();
    this.straight = false;
  }
  private lacks() { return this.way === "sweep" && !this.main ? (this.empty ? "Draw the line to follow first" : "It has to be one line, from one end to the other, without a fork") : this.empty ? "Draw a closed outline first" : "The outline is not closed yet"; }
  /** A line that was not closed can still be the way for something else. */
  followIt() { this.setValues({ how: "sweep" }); this.raise(); }
  /** Go on to the height. */
  raise() {
    this.settle();
    if (!this.enough) return studio.setNudge(this.lacks());
    if (this.main) return this.leaveSecond(true);
    this.finish();
    this.picked = [];
    this.hover = null;
    this.phase = "raise";
    this.aside();
    this.touch();
    this.modeChanged();
  }
  back() {
    this.phase = "draw";
    this.doing = "select";
    this.state.set({ problem: null, refused: false });
    this.look();
    this.touch();
    this.modeChanged();
  }
  /** The pointer means something else now. */
  private modeChanged() { studio.afterTool.forEach((run) => run()); }

  protected get short() { return this.phase === "place"; }
  private loosePieces = 1;
  protected shown(made: Array<{ entry: Made }>) { this.loosePieces = made[0] ? inPieces(made[0].entry) : 1; studio.toolChanged(); }
  /** A sliver that was left in does not show, and a print of it falls apart. */
  note() {
    if (this.phase !== "raise" || this.loosePieces <= Math.max(1, this.body && !this.edit ? inPieces(studio.entry(this.body)) : 1)) return super.note();
    return `This makes ${this.loosePieces} loose pieces.${this.way === "pull" ? " Click an area to leave it out." : ""}`;
  }
  near() {
    if (this.phase !== "raise") return [];
    const world = this.world;
    if (this.way === "sweep") return (this.path?.line ?? []).map((piece) => { const { x, y } = along(piece, 0.5); return new THREE.Vector3(x, y, 0).applyMatrix4(world); });
    return this.outline.regions.flatMap((region) => region.outer.flatMap((piece) => [0, 0.5].map((t) => { const at = along(piece, t); return new THREE.Vector3(at.x, at.y, this.turning || this.stopsAt ? 0 : this.number("amount")).applyMatrix4(world); })));
  }
  pull(): Pull | null {
    if (this.phase !== "raise" || this.turning || this.way === "sweep" || this.state.get().values.end === "face" && this.way === "loft") return null;
    const region = this.outline.regions.filter((one) => one.on).sort((a, b) => b.area - a.area)[0];
    if (!region) return null;
    const world = this.world, box = new THREE.Box2();
    for (const piece of region.outer) for (const t of [0, 0.5]) { const at = along(piece, t); box.expandByPoint(new THREE.Vector2(at.x, at.y)); }
    // On the shape itself: the middle of an L is beside it.
    const middle = box.getCenter(new THREE.Vector2()), size = box.getSize(new THREE.Vector2()), tries = Array.from({ length: 169 }, (_, i) => ({ x: box.min.x + (size.x * ((i % 13) + 0.5)) / 13, y: box.min.y + (size.y * (Math.floor(i / 13) + 0.5)) / 13 }));
    const { x, y } = [middle, ...tries.sort((a, b) => apart(a, middle) - apart(b, middle))].find((at) => region.has(at)) ?? middle, way = new THREE.Vector3(0, 0, 1).transformDirection(world), cuts = this.cuts;
    // Pulled the other way it does the other thing.
    return { at: new THREE.Vector3(x, y, 0).applyMatrix4(world), way, value: this.stopsAt ? 0 : this.number("amount"), set: (amount) => this.setValues({ amount, ...(cuts && amount > 0 ? { through: false } : {}) }),
      ...(this.way === "pull" && { upTo: (event: PointerEvent) => this.upTo(event, new THREE.Vector3(x, y, 0).applyMatrix4(world), way), done: () => this.unlight() }) };
  }

  protected hides() { return this.first && this.phase === "draw" ? [(this.edit as Edit).body] : []; }
  holds() { return this.phase !== "place" && !this.empty ? "Finish the sketch first, or cancel it" : null; }

  // ---- steps back ----

  history() {
    if (this.phase === "place") return null;
    return { undo: this.phase === "raise" || this.past.length > 0 || this.spots.length > 0 || this.loose, redo: this.future.length > 0, go: (back: boolean) => {
      if (back && this.phase === "raise") return this.back();
      if (back && (this.loose || this.spots.length)) { this.loose = false; this.hover = null; if (this.last) { this.clearAsking(); this.touch(); } else this.finish(); return; }
      this.untry();
      const [from, to] = back ? [this.past, this.future] : [this.future, this.past], step = from.pop();
      if (!step) return;
      to.push({ drawing: this.drawing, flips: this.flips });
      this.drawing = step.drawing;
      this.flips = step.flips;
      this.laying = null;
      this.stopChain();
      this.picked = [];
      this.touch();
    } };
  }
  // ---- by numbers ----

  /** Put a shape in, or give the one that was just put in other numbers. */
  lay(shape: Laid | Shape) {
    const fresh = typeof shape === "string", base = fresh || !this.laying ? this.drawing : this.laying.base, laid = fresh ? begun(base, shape) : shape, next = withShape(base, laid);
    if (!next) return studio.setNudge("That does not fit. Try another size.");
    const drawing = spare(next, base);
    this.inSight(() => { if (fresh || !this.laying) { this.doing = "select"; this.put(drawing); } else this.drawing = drawing; });
    this.laying = { shape: laid, base };
    this.touch();
  }
  again() { const { laying } = this; if (laying) { this.laying = null; this.lay(another(laying.shape)); } }
  takeAway() { if (this.laying) this.put(this.laying.base); }

  /** Take a new drawing, as one step that can be taken back. */
  put(drawing: Drawing, flips = this.flips) {
    this.untry();
    this.laying = null;
    this.past.push({ drawing: this.drawing, flips: this.flips });
    this.future = [];
    this.drawing = drawing;
    this.flips = flips;
    this.picked = this.picked.filter((id) => drawing.points[id] ?? drawing.curves[id] ?? drawing.rules[id]);
    this.touch();
  }
  private take(change: Change, picked?: string[]) {
    if (!change.ok) { studio.setNudge(`${change.why}.`); return false; }
    if (picked) this.picked = picked;
    this.put(change.drawing);
    return true;
  }
  private touch() {
    studio.stage?.renderer.domElement.style.setProperty("cursor", this.mode.cursor ?? "");
    this.refresh();
  }

  // ---- keys ----

  key(name: string) {
    if (this.phase === "raise") { if (name === "Escape") { this.back(); return true; } return false; }
    if (this.phase === "place") return false;
    if (name === "Escape") {
      if (this.main && this.doing === "select" && !this.picked.length) { this.leaveSecond(false); return true; }
      if (this.spots.length || this.last || this.sizing || this.hold || this.ready) this.finish();
      else if (this.doing !== "select") this.choose("select");
      else if (this.picked.length) { this.picked = []; this.touch(); }
      else if (this.empty || this.edit) return false;
      else studio.setNudge("Press Extrude to go on, or Cancel to throw the drawing away");
      return true;
    }
    if (name === "X") { this.helper(); return true; }
    if (KEYS[name]) { this.choose(KEYS[name]); return true; }
    return /^[A-Z]$/.test(name); // every other letter would open a command and lose the drawing
  }
  drop() {
    if (this.phase !== "draw" || !this.picked.length) return;
    const next = copy(this.drawing), kept = this.picked.filter((id) => (next.curves[id]?.fixed ?? next.points[id]?.fixed));
    for (const id of this.picked) {
      if (next.rules[id]) delete next.rules[id];
      if (next.curves[id] && !next.curves[id].fixed) delete next.curves[id];
      if (next.points[id]) delete next.points[id].own;
      if (next.points[id] && !next.points[id].fixed) for (const [key, curve] of Object.entries(next.curves)) {
        if (curve.kind === "spline" && curve.through.includes(id) && curve.through.length > 2) curve.through = curve.through.filter((one) => one !== id);
        else if (pointsOf(curve).includes(id)) delete next.curves[key];
      }
    }
    if (kept.length === this.picked.length) return studio.setNudge("That belongs to the part, not to the drawing.");
    this.picked = [];
    this.put(sweep(next));
  }
  /** Lines to draw by, which are no part of the outline. */
  helper() {
    const mine = this.picked.filter((id) => this.drawing.curves[id] && !this.drawing.curves[id].fixed);
    if (!mine.length) return this.setOptions({ helper: !this.options.helper }); // for what is drawn next
    const next = copy(this.drawing), all = mine.every((id) => next.curves[id].helper);
    for (const id of mine) next.curves[id].helper = !all;
    this.put(next);
  }

  choose(doing: Doing) {
    this.finish();
    this.laying = null;
    this.doing = doing;
    this.ready = doing === "mirror" && this.picked.some((id) => this.drawing.curves[id]);
    if (doing === "size" && this.picked.length) { const picks = this.picked.filter((id) => !this.drawing.rules[id]), rule = sizeOf(this.drawing, picks); if (rule) { this.ask(picks, rule); return; } }
    if (doing === "round" && this.picked.length === 1 && this.drawing.points[this.picked[0]]) { this.roundAt(this.picked[0]); return; }
    if (doing !== "mirror" && doing !== "size") this.picked = [];
    this.touch();
  }
  setOptions(options: Partial<Sketch["options"]>) { this.options = { ...this.options, ...options }; this.touch(); }

  // ---- rules and sizes ----

  get offers(): Offer[] { return offers(this.drawing, this.picked); }
  accept(offer: Offer) {
    if (offer.run) { this.take(offer.run(this.drawing), []); return; }
    const tried = withRule(this.drawing, offer.rule as Rule);
    if (!tried.ok) return studio.setNudge(tried.why === "follows" ? "It is so already: it follows from the other sizes and rules." : "The sizes and rules that are there do not allow it.");
    this.put(tried.drawing);
  }
  /** What came from a file grows and shrinks about its middle, unless it is tied to something. */
  private fromMiddle(next: Drawing | null, { kind, on: [a, b] }: Rule): Drawing | null {
    if (!next || kind !== "distance" || !Object.values(next.curves).some((curve) => curve.kind === "traced" && curve.a === a && curve.b === b)) return next;
    const by = minus(between(this.drawing.points[a], this.drawing.points[b]), between(next.points[a], next.points[b])), moved = copy(next);
    for (const id of [a, b]) moved.points[id] = { ...moved.points[id], x: moved.points[id].x + by.x, y: moved.points[id].y + by.y };
    const stands = copy(moved);
    return solve(stands) && [a, b].every((id) => apart(stands.points[id], moved.points[id]) < 1e-6) ? moved : next;
  }
  /** Give a rule a value, or add it. Says why when it cannot be. */
  setSize(rule: Rule, value: number, id?: string): boolean {
    this.untry();
    if (!(value > 0) && rule.kind !== "across" && rule.kind !== "up") { studio.setNudge("A size has to be more than nothing."); return false; }
    if (id) {
      const next = this.fromMiddle(withValue(this.drawing, id, value), rule);
      if (!next) { studio.setNudge(`${rule.kind === "angle" ? `${value}°` : formatLength(value)} does not fit with the other sizes.`); return false; }
      this.put(next);
      return true;
    }
    // First as it is now, then as it should be: from the side it is on, and in small steps.
    const now = { ...rule, value: measure(this.drawing, rule) }, tried = withRule(this.drawing, now);
    if (!tried.ok) { studio.setNudge(tried.why === "follows" ? "This size follows from the others. Change one of those, or take one away." : "This size does not fit with the others."); return false; }
    const key = Object.keys(tried.drawing.rules).at(-1) as string, next = withValue(tried.drawing, key, value);
    if (!next) { studio.setNudge(`${rule.kind === "angle" ? `${value}°` : formatLength(value)} does not fit with the other sizes.`); return false; }
    this.put(next);
    return true;
  }
  /** The one size that the dial of a phone turns: what was asked for, or what is picked has one. */
  get sizeAt(): Rule | null {
    if (this.sizing) return this.sizing.rule;
    if (this.doing !== "select" || !this.picked.length) return null;
    const own = this.picked.length === 1 ? this.drawing.rules[this.picked[0]] : undefined;
    return own ? (isSize(own) ? own : null) : sizeOf(this.drawing, this.picked.filter((id) => !this.drawing.rules[id]));
  }
  private trial: Drawing | null = null; // the drawing before the dial began to turn
  private untry() { if (this.trial) this.drawing = this.trial; this.trial = null; }
  /** While the thumb is on the dial the drawing follows. It is one step, when the thumb is off. */
  trySize(rule: Rule, value: number) {
    const shown = this.drawing, before = this.trial;
    this.untry();
    const base = this.drawing, known = this.sizeKnown(rule), added = known ? null : withRule(base, { ...rule, value: measure(base, rule) }), from = known ? base : added?.ok ? added.drawing : null;
    const next = from && withValue(from, known ?? (Object.keys(from.rules).at(-1) as string), value);
    this.trial = next ? base : before;
    this.drawing = next || shown;
    this.touch();
  }
  turnSize(rule: Rule, value: number) { this.untry(); if (this.setSize(rule, value, this.sizeKnown(rule)) && rule.kind === "radius") this.lastRound = value; }

  /** Lights a rule up, on the drawing as well. */
  show(id: string) { this.picked = this.picked.includes(id) ? [] : [id]; this.touch(); }
  dropRule(id: string) { this.picked = [id]; this.drop(); }
  fill() {
    const next = missing(this.drawing, (drawing) => freedom(drawing).left);
    this.put(next);
    if (freedom(next).left) studio.setNudge("Some of it cannot be set by a length or a distance. Tie it to something with a rule.");
  }
  /** The first two loose ends that belong together. */
  closeGap() {
    const { gap } = this.outline;
    if (gap) this.take(close(this.drawing, gap.a, gap.b), []);
  }

  private ask(picks: string[], rule: Rule, id?: string) {
    this.sizing = { picks, rule, id };
    this.picked = picks;
    const name = rule.kind === "angle" ? "Angle" : rule.kind === "diameter" ? "Diameter" : rule.kind === "radius" ? "Radius" : rule.kind === "distance" && picks.length === 1 ? (this.drawing.curves[picks[0]]?.kind === "traced" ? "Width" : "Length") : "Distance";
    this.asking.set({ fields: [{ key: "value", label: name, unit: rule.kind === "angle" ? "°" : "mm", value: measure(this.drawing, rule) }], typed: {}, at: this.hover?.at ?? null, name });
    this.touch();
  }

  // ---- typing beside the pointer ----

  type(key: string, value: number | null) {
    const { typed: old, ...rest } = this.asking.get(), typed = { ...old };
    if (value === null) delete typed[key]; else typed[key] = value;
    this.asking.set({ ...rest, typed });
    this.follow();
  }
  /** Enter in one of the boxes: the shape is as typed. */
  enter() {
    if (this.loose) return this.settle();
    const { typed, fields } = this.asking.get();
    if (this.doing === "scale" && this.picture) {
      const [a, b] = this.ends, by = (typed.value ?? fields[0]?.value) / (b ? apart(a, b) : 0);
      if (!(by > 0) || !Number.isFinite(by)) return;
      const { picture: was } = this;
      this.setPicture({ ...was, x: a.x + (was.x - a.x) * by, y: a.y + (was.y - a.y) * by, width: was.width * by, height: was.height * by });
      this.choose("select");
      return this.look();
    }
    if (this.sizing) {
      const { rule, id } = this.sizing, value = typed.value ?? fields[0].value;
      if (!this.setSize(rule, value, id)) return;
      if (rule.kind === "radius" && id) this.lastRound = value;
      this.stopChain();
      this.picked = [];
      return this.touch();
    }
    if (!this.hover) return;
    if (this.doing === "offset" && this.hold) return this.offsetTo(this.hover.at);
    if (this.spots.length || this.last) this.spotDown(this.hover.snap ?? { at: this.hover.at, rules: [], guides: [] });
  }

  private clearAsking() { if (this.asking.get().fields.length) this.asking.set({ fields: [], typed: {}, at: null, name: "" }); }
  private stopChain() {
    this.untry();
    this.loose = false;
    this.spots = [];
    this.last = null;
    this.sizing = null;
    this.hold = null;
    this.ends = [];
    this.ready = false;
    this.clearAsking();
  }
  /** What a finger left with its sizes open is kept as it is. */
  settle() {
    const spot = this.hover?.snap;
    if (!this.loose || !spot) return;
    this.loose = false;
    this.hover = null;
    this.spotDown(spot);
  }
  /** Leave off in the middle of a shape. A smooth curve keeps the points it has. */
  finish() {
    this.settle();
    if (this.doing === "spline" && this.spots.length > 1) this.commit(this.spots);
    this.stopChain();
    this.touch();
  }

  // ---- the pointer ----

  takes(pick: Pick) { return pick.kind === "face" && !scanned(studio.session?.body(pick.body)) && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"; }
  want(hit: Hit) {
    if (this.edit && hit.view.id !== this.edit.body) return null;
    const pick: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null;
    return this.phase === "place" && pick && this.takes(pick) ? pick : null;
  }

  get mode(): PointerMode {
    if (this.phase === "place") return { edges: false, want: (hit) => this.want(hit), click: (pick, _, hit) => { if (pick) this.choosePlace(pick); else if (this.edit) studio.setNudge("Click a flat face of the same part."); else if (hit) studio.setNudge(scanned(hit.view.body) ? NO_EDGES : "That face is not flat. Click a flat one, or the workplane."); else this.onGround(); } };
    if (this.phase === "raise" && this.way === "loft" && this.state.get().values.end === "face" && !this.end) return { edges: false, want: (hit) => { const pick: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null; return pick && this.takes(pick) ? pick : null; }, click: (pick) => (pick ? this.endOn(pick) : studio.setNudge("Click a flat face for it to end on.")) };
    if (this.phase === "raise" && this.aims) return { edges: false, want: (hit) => { const pick: Pick | null = hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null; return pick && hit.view.face(hit.face!)?.surfaceType === "plane" ? pick : null; }, click: (pick) => { if (pick) this.endAt(pick); else studio.setNudge("Click a flat side"); } };
    if (this.phase === "raise") return { edges: false, want: () => null, click: (_, event) => { if (this.way !== "sweep") this.choosePart(this.areaAt(event)); } };
    return {
      edges: false,
      cursor: this.doing === "select" || this.doing === "trim" ? "" : "crosshair",
      want: () => null,
      click: () => { if (this.picked.length) { this.picked = []; this.touch(); } },
      pan: true,
      press: (event) => this.press(event),
      cancel: () => { this.stopDrag?.(); this.takeBack?.(); this.takeBack = this.finger = null; this.touch(); },
      move: (_, event) => { if (!this.loose) this.follows(event); },
    };
  }
  /** The outline of a face is what a loft ends in. */
  private endOn(pick: Pick) {
    const view = studio.views.get(pick.body), plane = view && pick.kind === "face" ? planeOn(view, pick.id) : null;
    if (!view || !plane || pick.kind !== "face") return;
    const frame = frameOf(plane), drawing = clean(view, pick.id, frame), into = this.world.invert().multiply(view.group.matrix).multiply(frame);
    for (const [id, curve] of Object.entries(drawing.curves)) if (!isAxis(id)) curve.fixed = false;
    const loops = outline(drawing).loops, whole = loops.length > 0 && !outline(drawing).gap;
    if (!whole) return studio.setNudge("The edge of that face is not only straight lines and arcs. Click another one, or draw the outline.");
    this.end = { plane: specOf(into), profile: toProfile(loops[0]) }; // a hole in the face is left out
    this.touch();
  }
  private choosePlace(pick: Pick) {
    if (studio.session?.body(pick.body)?.locked) return studio.setNudge("This body is locked. Unlock it in the model tree to change it.");
    this.onFace(pick);
  }

  /** Where the lines are seen: on top of what is pulled up, so that an area is clicked on the shape itself. */
  private get onTop() {
    const world = this.world, high = this.phase === "raise" && this.way === "pull" && !this.turning && !this.stopsAt && !this.cuts ? Math.max(0, this.number("amount")) : 0;
    return high ? world.multiply(new THREE.Matrix4().makeTranslation(0, 0, high)) : world;
  }
  /** The place on the sheet under the pointer. */
  private onSheet(event: { clientX: number; clientY: number }, frame = this.onTop): XY | null {
    const { stage } = studio;
    if (!stage) return null;
    const back = frame.clone().invert(), { ray } = stage.ray(event.clientX, event.clientY), from = ray.origin.clone().applyMatrix4(back), way = ray.direction.clone().transformDirection(back);
    if (Math.abs(way.z) < 1e-6) return null;
    const t = -from.z / way.z;
    return t < 0 ? null : { x: from.x + way.x * t, y: from.y + way.y * t };
  }
  /** On top of the pulled shape, or at its foot, where the drawing lies. */
  private areaAt(event: { clientX: number; clientY: number }) {
    const top = this.onSheet(event);
    return top && this.outline.regions.some((region) => region.has(top)) ? top : this.onSheet(event, this.world);
  }
  /** Millimetres that a few pixels are. */
  private get reach() { return REACH * (this.byFinger ? (this.doing in KITS ? 1.75 : 2.3) : 1) * (studio.stage?.pixelSize(new THREE.Vector3().setFromMatrixPosition(this.world)) ?? 0.1); }

  private choosePart(at: XY | null) {
    if (!at) return;
    if (this.turning) {
      const id = under(this.drawing, at, this.reach * 1.5, "curve");
      if (!id || this.drawing.curves[id].kind !== "line") return studio.setNudge("Click a straight line for it to turn round.");
      this.axis = id;
      this.aside();
      return this.touch();
    }
    const region = this.outline.regions.find((one) => one.has(at));
    if (!region) return;
    const known = this.flips.findIndex((flip) => region.has(flip)), flips = known >= 0 ? this.flips.filter((_, i) => i !== known) : [...this.flips, at];
    if (!outline(this.drawing, flips).loops.length) return studio.setNudge("Something has to be left.");
    this.flips = flips;
    this.touch();
  }

  private from(): SnapFrom {
    if (this.doing === "line" && this.last) {
      const { curve, point } = this.last;
      return { start: this.drawing.points[point], startId: point, last: curve, way: arrival(this.drawing, curve, point) };
    }
    return (this.doing === "line" || this.doing === "slot" || this.doing === "arc") && this.spots.length === 1 ? { start: this.spots[0].at } : {};
  }
  private snapped(event: PointerEvent, at: XY) {
    const { snap: on, grid } = prefs.get();
    return event.altKey || !on ? { at, rules: [], guides: [] } : snap(this.drawing, at, this.reach, this.step(grid), this.from());
  }

  /** A finger cannot tell 1 mm from 2 on a small screen, so it goes by steps of at least six pixels. */
  private step(grid: number) {
    if (!this.byFinger || !grid) return gridFor(grid, this.reach);
    const least = (this.reach / (REACH * 1.75)) * 6;
    for (let ten = grid; ; ten *= 10) for (const by of [1, 2, 5]) if (ten * by >= least) return ten * by;
  }

  private follows(event: PointerEvent) {
    const at = this.onSheet(event);
    if (!at) return;
    const drawing = this.doing in KITS, spotted = drawing ? this.snapped(event, at) : null;
    this.hover = { at, snap: spotted, over: drawing ? null : under(this.drawing, at, this.reach * 1.2, this.doing === "round" ? "point" : ["trim", "extend", "offset", "mirror"].includes(this.doing) ? "curve" : "any") };
    if (!this.sizing) this.boxes();
    this.follow();
  }
  /** The boxes for the shape that is being drawn, with what it measures under the pointer. */
  private boxes() {
    const { hover, doing } = this, { typed } = this.asking.get();
    if (!hover) return;
    if (doing === "offset" && this.hold) return this.asking.set({ fields: [{ key: "distance", label: "Distance", unit: "mm", value: this.farFrom(hover.at), min: 0.01 }], typed, at: hover.at, name: "Offset" });
    const spots = this.spotsSoFar();
    if (!spots) return this.clearAsking();
    const kit = KITS[doing as DrawId];
    this.asking.set({ fields: kit.entries(spots.map((spot) => spot.at), this.options), typed, at: hover.at, name: doing });
  }
  /** The clicks so far and the pointer as the next one, or null before the first. */
  private spotsSoFar(): Snap[] | null {
    if (!(this.doing in KITS) || !this.hover?.snap) return null;
    const { drawing, last } = this, spots = this.doing === "line" && last ? [{ at: drawing.points[last.point], point: last.point, rules: [], guides: [] }] : this.spots;
    return spots.length ? [...spots, this.hover.snap] : null;
  }
  private follow() { studio.repaint(); }

  private farFrom(at: XY) {
    const curve = this.drawing.curves[this.hold as string], far = Math.min(...pieces(this.drawing, curve).map((piece) => apart(along(piece, nearestOn(piece, at)), at))), { snap: on, grid } = prefs.get();
    return on && grid ? Math.max(grid, Math.round(far / grid) * grid) : far;
  }
  private offsetTo(at: XY) {
    const far = this.asking.get().typed.distance ?? this.farFrom(at), change = offset(this.drawing, this.hold as string, at, far);
    if (this.take(change)) { this.stopChain(); this.touch(); }
  }

  private press(event: PointerEvent): boolean {
    const at = this.onSheet(event);
    if (!at) return false;
    this.byFinger = event.pointerType === "touch";
    if (this.byFinger && this.doing in KITS) return this.draws(event);
    this.settle();
    this.follows(event);
    if (this.doing === "centre" && this.picture) { this.setPicture({ ...this.picture, x: this.picture.x - at.x, y: this.picture.y - at.y }); this.choose("select"); return true; }
    if (this.doing === "scale") {
      if (this.ends.length > 1) return true;
      this.ends = [...this.ends, at];
      if (this.ends.length === 2) this.asking.set({ fields: [{ key: "value", label: "Real length", unit: "mm", value: apart(this.ends[0], at), min: 0.01 }], typed: {}, at, name: "Real length" });
      this.touch();
      return true;
    }
    if (this.doing in KITS) {
      const first = !this.spots.length && !this.last, spot = this.hover!.snap!, now = { at: performance.now(), x: event.clientX, y: event.clientY }, again = now.at - this.lastPress.at < TWICE && Math.hypot(now.x - this.lastPress.x, now.y - this.lastPress.y) < STILL;
      this.lastPress = now;
      if (again && !first && KITS[this.doing as DrawId].clicks === Infinity) { this.finish(); return true; } // a double click ends the chain
      this.spotDown(spot);
      if (first && this.spots.length) this.dragOut(event);
      return true;
    }
    const over = this.hover?.over ?? null, shift = event.shiftKey || event.ctrlKey || event.metaKey;
    switch (this.doing) {
      case "select":
        if (!over) return false;
        this.grab(event, over, at, shift || this.byFinger); // a finger has no Shift: each touch adds to the pick
        return true;
      case "size": {
        if (!over) return Boolean(this.sizing);
        const picks = this.picked.length === 1 && this.picked[0] !== over ? [this.picked[0], over] : [over], rule = sizeOf(this.drawing, picks, at);
        if (rule) this.ask(picks, rule, this.sizeKnown(rule));
        else { this.stopChain(); this.picked = picks.length === 2 ? [over] : picks; this.touch(); if (picks.length === 2) studio.setNudge("There is no size between those two."); }
        return true;
      }
      case "trim": if (over) this.take(trim(this.drawing, over, at)); return true;
      case "extend": if (over) this.take(extend(this.drawing, over, at)); return true;
      case "round": if (over) this.roundAt(over); else studio.setNudge("Click a corner where two straight lines meet."); return true;
      case "offset":
        if (this.hold) this.offsetTo(at);
        else if (over) {
          const tried = offset(this.drawing, over, beside(at), 0.02);
          if (isAxis(over) || (!tried.ok && this.drawing.curves[over].fixed)) studio.setNudge("Click a line, an arc or a circle of the drawing."); else { this.hold = over; this.boxes(); this.touch(); }
        }
        return true;
      case "mirror":
        if (!over) return true;
        if (this.ready) { if (this.take(mirror(this.drawing, this.picked, over), [])) { this.stopChain(); this.doing = "select"; this.touch(); } }
        else { this.picked = this.picked.includes(over) ? this.picked.filter((id) => id !== over) : [...this.picked, over]; this.touch(); }
        return true;
    }
    return false;
  }
  private sizeKnown(rule: Rule) { return Object.entries(this.drawing.rules).find(([, one]) => isSize(one) && !one.same && one.kind === rule.kind && one.on.length === rule.on.length && one.on.every((id) => rule.on.includes(id)))?.[0]; }

  private roundAt(point: string) {
    const change = round(this.drawing, point, this.lastRound);
    const again = change.ok ? change : round(this.drawing, point, 0.5); // a corner with little room starts small
    if (!again.ok) { studio.setNudge(`${change.ok ? again.why : (change as { why: string }).why}.`); return; }
    this.put(again.drawing);
    const id = Object.keys(this.drawing.rules).at(-1) as string;
    this.ask([this.drawing.rules[id].on[0]], this.drawing.rules[id], id);
  }

  /** A finger draws by pulling, and sees beside it what it hides. Resting first moves the start; a tap puts one place down. */
  private draws(event: PointerEvent) {
    this.settle();
    this.follows(event);
    const kit = KITS[this.doing as DrawId], from = { x: event.clientX, y: event.clientY }, { spots, last } = this, fresh = !this.going, chain = kit.clicks === Infinity && this.doing !== "line";
    let aiming = !fresh || chain, moved = false;
    const show = (at: PointerEvent) => { const box = studio.stage?.host.getBoundingClientRect(); this.finger = box ? { x: at.clientX - box.left, y: at.clientY - box.top } : null; };
    this.takeBack = () => { this.spots = spots; this.last = last; this.hover = null; this.loose = false; this.clearAsking(); };
    show(event);
    this.touch();
    this.listen((move) => {
      if (!event.isPrimary || move.pointerId !== event.pointerId) return;
      if (!moved && Math.hypot(move.clientX - from.x, move.clientY - from.y) > STILL * 1.6) {
        moved = true;
        if (!aiming && move.timeStamp - event.timeStamp > REST) aiming = true; // when the finger did it, not when a slow phone came round to it
        else if (!aiming && this.hover?.snap) { const spot = this.hover.snap; this.spotDown(spot); if (!this.spots.length) return this.stopDrag?.(); }
      }
      show(move);
      this.follows(move);
    }, (up) => {
      if (moved) this.follows(up);
      this.finger = this.takeBack = null;
      const spot = this.hover?.snap, open = this.asking.get().fields.length > 0, lastOne = this.doing === "line" ? !fresh || this.spots.length > 0 : this.spots.length + 1 >= kit.clicks;
      if (!spot) return this.touch();
      // The last place of a shape waits, so that its sizes can be set. On a point that is there already it is just right.
      if (!chain && lastOne && kit.clicks > 1 && open && !spot.point) { this.loose = true; return this.touch(); }
      this.hover = null;
      this.spotDown(spot);
      this.touch();
    });
    return true;
  }
  lens() {
    const { finger, hover } = this;
    if (!finger || this.phase !== "draw") return null;
    const { fields, typed } = this.asking.get(), sizes = fields.map(({ key, unit, value }) => (unit === "°" ? `${Math.round(typed[key] ?? value)}°` : formatLength(typed[key] ?? value)));
    const across = fields[0]?.key === "width" && fields[1]?.key === "height"; // 55 × 40 mm
    return { ...finger, text: [across ? `${formatLength(typed.width ?? fields[0].value, { unit: false })} × ${sizes[1]}` : sizes.join(", "), hover?.snap?.word].filter(Boolean).join(", ") };
  }

  /** The first press of a shape may also be dragged to the second place. */
  private dragOut(event: PointerEvent) {
    this.listen((move) => this.follows(move), (up) => { if (Math.hypot(up.clientX - event.clientX, up.clientY - event.clientY) > STILL && this.hover?.snap) { this.follows(up); this.spotDown(this.hover.snap); } });
  }
  private listen(move: (event: PointerEvent) => void, up: (event: PointerEvent) => void) {
    let waiting: PointerEvent | null = null;
    const run = () => { if (waiting) move(waiting); waiting = null; };
    const onMove = (event: PointerEvent) => { if (!waiting) requestAnimationFrame(run); waiting = event; };
    const stop = () => { window.removeEventListener("pointermove", onMove); window.removeEventListener("pointerup", onUp); this.stopDrag = null; };
    const onUp = (event: PointerEvent) => { if (waiting) move(event); waiting = null; stop(); up(event); };
    this.stopDrag = stop;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  /** One more place of the shape that is being drawn. */
  private spotDown(spot: Snap) {
    const kit = KITS[this.doing as DrawId], { typed } = this.asking.get(), chain = this.last ? [{ at: this.drawing.points[this.last.point], point: this.last.point, rules: [], guides: [] }] : this.spots;
    if (!chain.length) {
      const why = kit.start?.(this.drawing, spot);
      if (why) return studio.setNudge(`${why}.`);
      if (kit.clicks === 1) return this.commit([spot]);
      this.spots = [spot];
      this.clearAsking();
      return this.touch();
    }
    const all = [...chain, spot], hand = Object.keys(typed).length > 0, at = kit.place(all.map((one) => one.at), typed, this.options), placed: Snap = hand ? { at, rules: apart(at, spot.at) < 1e-9 ? spot.rules : spot.rules.filter((rule) => rule.line && typed.angle === undefined), guides: [] } : spot;
    if (hand && apart(at, spot.at) < 1e-9 && spot.point) placed.point = spot.point;
    if (apart(placed.at, chain[chain.length - 1].at) < 1e-6) return; // the same place again
    const spots = [...chain, placed];
    this.sizesTyped = { ...this.sizesTyped, ...typed };
    this.asking.set({ ...this.asking.get(), typed: {} });
    if (this.doing === "spline" && spots.length > 2 && placed.point && placed.point === spots[0].point) { this.commit([...chain, spots[0]]); this.stopChain(); return this.touch(); }
    if (this.doing === "line" || spots.length >= kit.clicks) return this.commit(spots);
    this.spots = spots;
    this.boxes();
    this.touch();
  }
  private sizesTyped: Typed = {};

  private commit(spots: Snap[]) {
    const next = copy(this.drawing), kit = KITS[this.doing as DrawId], typed = this.sizesTyped;
    this.sizesTyped = {};
    const made = this.drawn(next, kit.make(next, spots, typed, this.options));
    if (!made.length) { this.spots = []; return this.touch(); }
    if (!solve(next)) { studio.setNudge("That does not fit with what is drawn already."); return this.quit(); }
    // What it caught on may say more than was free: what follows from the rest is left out.
    this.inSight(() => this.put(spare(next, this.drawing)));
    this.spots = [];
    this.clearAsking();
    if (this.doing === "line") {
      const line = this.drawing.curves[made[0]] as { a: string; b: string }, joined = Object.entries(this.drawing.curves).some(([id, curve]) => id !== made[0] && !curve.fixed && pointsOf(curve).includes(line.b));
      this.last = joined ? null : { curve: made[0], point: line.b };
    }
    this.boxes();
    this.touch();
  }
  /** With construction lines on, what is drawn is only there to draw by. */
  private drawn(drawing: Drawing, made: string[]) {
    if (this.options.helper) for (const id of made) if (drawing.curves[id]) drawing.curves[id].helper = true;
    return made;
  }
  private quit() { this.stopChain(); this.touch(); }

  /** Take hold of a point, a line or a round edge and move it. The rules go along. */
  private grab(event: PointerEvent, id: string, start: XY, add: boolean) {
    const from = { x: event.clientX, y: event.clientY }, { points, curves } = this.drawing, curve = curves[id], held = points[id] ? [id] : curve.kind === "circle" ? [id] : pointsOf(curve), before = this.drawing;
    let moving = false, good = before;
    this.takeBack = () => { this.drawing = before; this.hover = null; };
    this.listen((move) => {
      const at = this.onSheet(move);
      if (!at || (!moving && Math.hypot(move.clientX - from.x, move.clientY - from.y) < STILL)) return;
      if (!moving && (points[id]?.fixed || curve?.fixed)) return;
      if (!moving) { moving = true; this.picked = [id]; }
      const next = copy(good), users = new Set(Object.entries(next.curves).flatMap(([key, one]) => (held.some((point) => pointsOf(one).includes(point)) ? [key] : [])));
      const spotted = points[id] ? (move.altKey || !prefs.get().snap ? { at, rules: [], guides: [] } as Snap : snap(this.drawing, at, this.reach, this.step(prefs.get().grid), { skip: new Set([id, ...users, ...[...users].flatMap((key) => pointsOf(next.curves[key]))]) })) : null, way = minus(at, start);
      if (spotted) Object.assign(next.points[id], spotted.at);
      else if (curve.kind === "circle") { const own = next.curves[id]; if (own.kind === "circle") own.r = Math.max(0.05, rounded(apart(next.points[own.c], at))); }
      else if (curve.kind === "arc") { const own = next.curves[id]; if (own.kind === "arc") { const c = next.points[own.c], r = Math.max(0.05, rounded(apart(c, at))); for (const end of [own.a, own.b]) if (!next.points[end].fixed) { const out = unit(minus(next.points[end], c)); next.points[end].x = c.x + out.x * r; next.points[end].y = c.y + out.y * r; } } }
      else for (const point of held) if (!next.points[point].fixed) { next.points[point].x = before.points[point].x + rounded(way.x); next.points[point].y = before.points[point].y + rounded(way.y); }
      if (solve(next, held)) good = next;
      this.drawing = good;
      this.hover = { at, snap: spotted, over: null };
      if (this.byFinger) { const box = studio.stage?.host.getBoundingClientRect(); this.finger = box ? { x: move.clientX - box.left, y: move.clientY - box.top } : null; }
      this.touch();
    }, () => {
      this.hover = this.finger = this.takeBack = null;
      if (!moving) { this.picked = add ? (this.picked.includes(id) ? this.picked.filter((one) => one !== id) : [...this.picked, id]) : [id]; return this.touch(); }
      this.drawing = before;
      const drop = points[id] ? this.dropped(good, id) : null;
      this.put(drop ?? good);
    });
  }
  /** A point let go on another point becomes one with it. */
  private dropped(drawing: Drawing, id: string): Drawing | null {
    const other = Object.keys(drawing.points).find((one) => one !== id && one !== "ox" && one !== "oy" && apart(drawing.points[one], drawing.points[id]) < 1e-4 && Object.values(drawing.curves).some((curve) => pointsOf(curve).includes(one)));
    if (!other) return null;
    const joined = weld(drawing, other, id);
    return joined.ok ? joined.drawing : null;
  }

  // ---- what it shows ----

  sheet(): SheetScene | null {
    if (this.phase === "place") return null;
    const spots = this.phase === "draw" ? this.spotsSoFar() : null, shape = copy(this.drawing);
    let fresh: string[] = [];
    if (spots) {
      const kit = KITS[this.doing as DrawId], { typed } = this.asking.get(), at = kit.place(spots.map((spot) => spot.at), typed, this.options);
      fresh = this.drawn(shape, kit.make(shape, [...spots.slice(0, -1), { ...spots[spots.length - 1], at, point: undefined, rules: [] }], {}, this.options));
    } else if (this.doing === "offset" && this.hold && this.hover) {
      const change = offset(this.drawing, this.hold, this.hover.at, this.asking.get().typed.distance ?? this.farFrom(this.hover.at));
      if (change.ok) { fresh = change.made ?? []; Object.assign(shape, change.drawing); }
    }
    return drawnScene({ frame: this.onTop, drawing: this.drawing, shape, fresh, free: this.free, outline: this.outline, picked: this.picked, over: this.hover?.over ?? null, snap: this.phase === "draw" ? this.hover?.snap ?? null : null, raised: this.phase === "raise", drawingOn: this.going, picking: this.doing === "select", onPart: studio.views.size > 0 && !this.first, axis: this.phase === "raise" && this.turning ? this.axis : null, start: this.spots[0]?.at ?? this.ends[0] ?? null, picture: this.phase === "draw" && !this.main && this.picture ? { ...this.picture, image: pictures.image(this.picture, () => this.touch()) } : null, pick: (id) => { this.picked = this.picked.includes(id) ? [] : [id]; this.touch(); } });
  }
  dims(): Dim[] {
    if (this.phase !== "draw") return [];
    const free = this.doing === "select" && !this.stopDrag ? sizeOf(this.drawing, this.picked.filter((id) => !this.drawing.rules[id])) : null;
    // By numbers only the sizes of the shape at hand are in the picture: the others are in the list.
    const { laying } = this, drawing = laying ? { ...this.drawing, rules: Object.fromEntries(Object.entries(this.drawing.rules).filter(([id, rule]) => !laying.base.rules[id] && isSize(rule) && measure(this.drawing, rule) > 1e-6)) } : this.drawing;
    return drawnDims(drawing, this.outline, this.world, studio.stage?.pixelSize(new THREE.Vector3().setFromMatrixPosition(this.world)) ?? 0.2, free && !this.sizeKnown(free) ? free : null, (rule, value, id) => this.setSize(rule, value, id));
  }
  /** Keeps the picture for this sheet, or takes it away. */
  setPicture(picture: Under | null) {
    this.picture = picture;
    if (!pictures.keep(this.frame, picture)) studio.setNudge("The picture is too large to be remembered here. It is there until you close the sketch.");
    this.touch();
  }
  /** Every rule that is not a size, for the list in the panel. */
  ties() { return Object.entries(this.drawing.rules).filter(([, rule]) => !isSize(rule)).map(([id, rule]) => ({ id, rule })); }
  /** Every size, for the list in the panel. */
  sizes() { return Object.entries(this.drawing.rules).filter(([, rule]) => isSize(rule) && !rule.same).map(([id, rule]) => ({ id, rule })); }
}

const beside = (at: XY): XY => ({ x: at.x + 1e-3, y: at.y + 1e-3 });
const rounded = (value: number) => { const { snap: on, grid } = prefs.get(); return on && grid ? Math.round(value / grid) * grid : value; };
/** Far out the grid is finer than a pixel and would only be in the way of everything else, so it grows by tens. */
const gridFor = (grid: number, reach: number) => { let step = grid; while (step && step < reach / 4) step *= 10; return step; };

function moved(piece: { kind: "arc"; c: XY; r: number; from: number; sweep: number }, to: (at: XY) => XY) {
  const a = to(along(piece, 0)), c = to(piece.c), near = to({ x: piece.c.x + piece.r * Math.cos(piece.from + piece.sweep * 1e-3), y: piece.c.y + piece.r * Math.sin(piece.from + piece.sweep * 1e-3) }), from = Math.atan2(a.y - c.y, a.x - c.x);
  const turn = (a.x - c.x) * (near.y - c.y) - (a.y - c.y) * (near.x - c.x) > 0 ? 1 : -1;
  return { kind: "arc" as const, c, r: piece.r, from, sweep: Math.abs(piece.sweep) * turn };
}

/** Leave out new rules that say nothing new. */
function spare(next: Drawing, before: Drawing): Drawing {
  const fresh = Object.keys(next.rules).filter((id) => !before.rules[id] && !isSize(next.rules[id]));
  let left = freedom(next).left;
  for (const id of fresh.reverse()) {
    const rule = next.rules[id];
    delete next.rules[id];
    const now = freedom(next).left;
    if (now > left) next.rules[id] = rule; else left = now;
  }
  return next;
}
