// The studio itself, outside React: which project is open, what is selected, which command is running, and the
// one road by which anything changes the document. Components read `ui` and call these methods.

import * as THREE from "three";
import { Session } from "@/doc/session";
import { codeFor, makerId, pieceOf, scriptWith, shows, type Maker, type Sizes } from "@/doc/makers";
import type { Sample, Scan } from "@/doc/samples";
import { scripted } from "@/doc/partName";
import { footOn, looseOf, type Loose } from "@/doc/loose";
import { createProject, importFile, manageProject, openThing, previewOp, readCatalog, readDocument, Refused, savePicture, sendOp, titleOf, type Thing } from "@/doc/service";
import { faceTarget, facesTarget } from "@/doc/target";
import { byScript, featureName, partsOf, type Shape } from "@/doc/shapes";
import { markOpened, type OldProject } from "@/doc/older/list";
import type { Body, Change, Entry, Feature, Heavy, Op, OpReply, Transform, Vec3 } from "@/doc/types";
import type { Tool } from "@/tools/Tool";
import { BodyView, placement, transformOf } from "@/view/BodyView";
import type { PointerMode } from "@/view/Pointer";
import { canResize, resizeArgs, sizeOf, standing, withSize } from "@/view/resize";
import { freeSpot } from "@/view/snap";
import type { Stage } from "@/view/Stage";
import { copied, keepCopied } from "./clipboard";
import type { MenuItem } from "./Menu";
import { prefs } from "./prefs";
import { scanned } from "./scan";
import { small } from "./small";
import { follow, frameOf, type PlaneSpec } from "@/sketch/place";
import { did } from "./guide";
import { Store } from "./store";
import { parseLength } from "./units";

/** A point is an end of an edge, "o1.e3:start". Only Measure picks those. */
export type Pick = { body: string; kind: "body" } | { body: string; kind: "face" | "edge" | "point"; id: string };
/** The cut through everything: across an axis or along a face, `at` mm along `normal` from the middle of the workplane. */
export type Cut = { axis: "x" | "y" | "z" | "face"; normal: [number, number, number]; at: number; flip: boolean };
/** Where the workplane lies when it is not on the ground: on a side of a body, in that body's own frame. */
export type Workplane = { body: string; plane: PlaneSpec; words: string };
export type Panel = "inspector" | "agent" | "check" | "drawing" | "export" | "settings";
export type Notice = { /** The engine answered, and said no. */ refused?: boolean; id: number; text: string; hint?: string; tone: "info" | "error"; stay?: boolean; press?: { label: string; run(): void } };
type FeedItem = { rev: number; label: string; actor: "person" | "agent"; at: number };

export type Ui = {
  screen: "home" | "project";
  project: string | null;
  opening: boolean;
  problem: string | null; // set when the service cannot be reached
  selection: Pick[];
  step: string | null; // the feature shown in the inspector, on the selected body
  tool: Tool | null;
  toolTick: number; // counts changes inside the open command, for the 3D view
  panel: Panel;
  panels: boolean; // false while the model tree and the right side are put away
  dialog: "add" | "search" | "maker" | "heavy" | "to-cad" | "unit" | "join" | "attach" | "things" | "model" | "share" | null;
  heavy: Heavy | null; // the file that dialog "heavy" is about
  notice: Notice | null;
  pulling: "move" | "turn" | "keys" | null; // a body is being dragged, or moved with the arrow keys
  nudge: { text: string; at: number; /** What helps lies on the shelf, so that is lit. */ shelf?: boolean } | null; // why the last press did nothing
  busy: string | null;
  menu: { label: string; groups: MenuItem[][]; at: { x: number; y: number }; back: HTMLElement | null; /** Shown round the finger first; the groups are what More opens on a computer. */ wheel?: MenuItem[] } | null; // opened by a touch, a hold or a right-click
  feed: FeedItem[];
  cut: Cut | null;
  plane: Workplane | null;
  ruler: Vec3 | null; // where it stands, in the world
};

const USUAL = [5, 2000]; // mm. A file whose longest side is outside of this was probably drawn in another unit
/** A project gets the name of the file it began with. */
const fileName = (name: string) => name.replace(/\.\w+$/, "").replace(/[^\w-]+/g, "-").replace(/^-+/, "").slice(0, 60) || "untitled";
const PICTURE_AFTER = 5000; // ms without a change

/** Panels that stay when something is picked: they are about it, or work beside it. */
const STAY: Panel[] = ["agent", "check", "drawing", "export"];

/** Something was joined to it or cut out of it, and can come out again. */
export const holdsOthers = (body: Body) => Boolean(body.features?.slice(1).some((step) => step.type === "group"));

export class Studio {
  readonly ui = new Store<Ui>({ screen: "home", project: null, opening: false, problem: null, selection: [], step: null, tool: null, toolTick: 0, panel: "inspector", panels: true, dialog: null, heavy: null, notice: null, pulling: null, nudge: null, busy: null, menu: null, feed: [], cut: null, plane: null, ruler: null });
  session: Session | null = null;
  stage: Stage | null = null;
  readonly views = new Map<string, BodyView>();
  /** Fires after the bodies on screen were replaced, for handles that sit on them. */
  readonly afterShow = new Set<() => void>();
  /** What clicks mean when no command is open. */
  everyday: PointerMode | null = null;
  /** The ready-made parts, as the service describes them. Empty until it has answered. */
  parts: Shape[] = [];
  readonly edgeColor = new THREE.Color("#0b0d12");
  private notices = 0;
  /** The copies that were made last, and where the first ones stood. */
  private twins: Array<{ id: string; was: Transform }> = [];
  private preparing = 0;
  private pictureTimer = 0;
  private pictureDue = false;
  private unsubscribe = () => {};

  // ---- projects ----

  async openProject(name: string) {
    await this.closeProject();
    if (!this.parts.length) void readCatalog().then((catalog) => { this.parts = partsOf(catalog); this.ui.set({ toolTick: this.ui.get().toolTick + 1 }); }).catch(() => {}); // the shapes still work without it
    const session = new Session(name);
    this.session = session;
    this.ui.set({ screen: "project", project: name, opening: true, problem: null, selection: [], step: null, tool: null, panel: "inspector", panels: small.get().on ? false : this.ui.get().panels, feed: [], cut: null, plane: null, ruler: null });
    session.onChange = (change) => this.heard(change);
    this.unsubscribe = session.subscribe(() => this.show());
    try {
      await session.open();
      if (this.session !== session) return;
      this.stage?.frame(this.stage.contentBox(), { animate: false, direction: new THREE.Vector3(0.62, -0.78, 0.55) });
      const { warnings } = session.snapshot;
      if (warnings.length) this.say(`This project holds something this version of GaryCAD does not know: ${warnings.join(" ")}`, "It is kept as it is.");
    } catch (error) {
      this.ui.set({ problem: message(error).text });
    } finally {
      this.ui.set({ opening: false });
    }
  }

  async newProject(name = "untitled") {
    try {
      await this.openProject(await createProject(name));
    } catch (error) {
      this.fail(error);
    }
  }

  async openSample(sample: Sample) {
    this.ui.set({ busy: `Building the ${sample.label.toLowerCase()}…` });
    try {
      const name = await createProject(sample.id);
      await sendOp(name, { op: "batch", args: { ops: sample.bodies }, label: `Opened the sample ${sample.label}` });
      await this.openProject(name);
      this.pictureDue = true;
      window.setTimeout(() => void this.takePicture(), PICTURE_AFTER);
    } catch (error) {
      this.fail(error);
    }
    this.ui.set({ busy: null });
  }

  /** A file of our own to try the workshop with. */
  async openScan({ label, file }: Scan) {
    this.ui.set({ busy: `Opening the ${label.toLowerCase()}…` });
    try {
      const answer = await fetch(`/assets/samples/${file}`);
      if (!answer.ok) throw new Error("This file could not be fetched. Try again.");
      await this.openFiles([new File([await answer.blob()], `${label}.stl`)]);
    } catch (error) {
      this.fail(error);
    }
    this.ui.set({ busy: null });
  }

  /** Copy a project of the earlier studio, from this browser or from an .skf file, into a new one and open that. */
  async openOld(from: OldProject | File) {
    const name = from instanceof File ? from.name.replace(/\.skf$/i, "") : from.name;
    this.ui.set({ busy: `Reading ${name}…` });
    try {
      const [{ readPackage, readStored }, { bringOver }] = await Promise.all([import("@/doc/older/read"), import("@/doc/older/bring")]);
      const shapes = from instanceof File ? readPackage(new Uint8Array(await from.arrayBuffer())) : await readStored(from.id);
      const { project, notes } = await bringOver(name, shapes, (busy) => this.ui.set({ busy }));
      if (!(from instanceof File)) markOpened(from.id, project);
      await this.openProject(project);
      if (notes.length) this.ui.set({ notice: { id: ++this.notices, text: notes.join(" "), tone: "info", stay: true } });
    } catch (error) {
      this.fail(error);
    }
    this.ui.set({ busy: null });
  }

  async closeProject() {
    this.closeTool();
    if (!this.session) return;
    await this.takePicture();
    window.clearTimeout(this.preparing);
    this.unsubscribe();
    this.session.close();
    this.session = null;
    this.views.forEach((view) => view.dispose());
    this.views.clear();
  }

  async goHome() {
    await this.closeProject();
    this.ui.set({ screen: "home", project: null, selection: [], tool: null, dialog: null, menu: null, problem: null });
  }

  async renameProject(name: string) {
    const project = this.ui.get().project;
    if (!project || !name || name === titleOf(project)) return;
    try {
      await this.openProject(await manageProject(project, "rename", name));
    } catch (error) {
      this.fail(error);
    }
  }

  // ---- what is on screen ----

  attach(stage: Stage) {
    this.stage = stage;
    this.show();
    if (this.session?.snapshot.doc.rev !== -1) stage.frame(stage.contentBox(), { animate: false });
  }

  detach() {
    this.views.forEach((view) => view.dispose());
    this.views.clear();
    this.stage = null;
  }

  set edges(color: string) {
    this.edgeColor.set(color);
    this.views.forEach((view) => view.lines.material.color.copy(this.edgeColor));
    this.stage?.invalidate();
  }

  /** Bring the scene in line with the document. */
  show() {
    const { session, stage } = this;
    if (!session || !stage) return;
    const { doc, entries, meshes } = session.snapshot;
    for (const [id, view] of this.views) {
      if (doc.bodies.some((body) => body.id === id)) continue;
      view.dispose();
      this.views.delete(id);
    }
    for (const body of doc.bodies) {
      const entry = entries.get(body.id), mesh = meshes.get(body.id);
      if (!entry || !mesh) continue;
      let view = this.views.get(body.id);
      if (!view) {
        view = new BodyView(body.id);
        this.views.set(body.id, view);
        stage.bodies.add(view.group);
      }
      view.update(body, entry, mesh, this.edgeColor);
    }
    const selection = this.ui.get().selection.filter((pick) => this.exists(pick));
    if (selection.length !== this.ui.get().selection.length) this.ui.set({ selection });
    const step = this.ui.get().step;
    if (step && !this.selectedBody()?.features?.some((feature) => feature.id === step)) this.ui.set({ step: null });
    this.lightSelection();
    const { plane } = this.ui.get(), under = plane && this.views.get(plane.body), now = under && follow(under, plane.plane);
    if (plane && now !== plane.plane) this.ui.set({ plane: now ? { ...plane, plane: now } : null });
    stage.lay(this.ground);
    this.afterShow.forEach((run) => run());
    stage.invalidate();
    window.clearTimeout(this.preparing);
    this.preparing = window.setTimeout(this.prepare, 120);
  }

  /** From the workplane to the world. */
  get ground() {
    const { plane } = this.ui.get(), view = plane && this.views.get(plane.body);
    return view ? placement(view.body.transform).multiply(frameOf(plane.plane)) : new THREE.Matrix4();
  }
  /** Lay the workplane on a side, or with null back on the ground. */
  layPlane(plane: Workplane | null) {
    this.ui.set({ plane });
    this.show();
  }
  /** Upright on the workplane, at a place on it. */
  private onGround(pos: Transform["pos"]): Transform { return transformOf(this.ground.multiply(new THREE.Matrix4().makeTranslation(...pos))); }
  /** The boxes of what is in the way there, as seen from the workplane. On a side that is only what rises above it. */
  private around() {
    const views = [...this.views.values()].filter((view) => view.group.visible), back = this.ground.invert(), at = new THREE.Vector3();
    if (!this.ui.get().plane) return views.map((view) => view.worldBox());
    return views.flatMap((view) => {
      const seen = back.clone().multiply(view.group.matrix), points = view.data.positions, box = new THREE.Box3();
      for (let i = 0; i < points.length; i += 3) if (at.fromArray(points, i).applyMatrix4(seen).z > 0.01) box.expandByPoint(at);
      return box.isEmpty() ? [] : [box];
    });
  }

  /** One body per turn, so that fifty of them do not hold up the window either. */
  private prepare = () => {
    for (const view of this.views.values()) {
      if (view.ready) continue;
      view.prepare();
      this.preparing = window.setTimeout(this.prepare, 10);
      return;
    }
  };

  private exists(pick: Pick) {
    const entry = this.session?.snapshot.entries.get(pick.body);
    return Boolean(entry && (pick.kind === "body" || (pick.kind === "face" ? entry.faces : entry.edges).some((part) => part.id === pick.id.split(":")[0])));
  }

  private heard(change: Change) {
    const feed = [{ ...change, at: Date.now() }, ...this.ui.get().feed].slice(0, 200);
    this.ui.set({ feed });
    window.clearTimeout(this.pictureTimer);
    this.pictureDue = true;
    this.pictureTimer = window.setTimeout(() => void this.takePicture(), PICTURE_AFTER);
    if (change.actor === "agent" && this.stage) {
      const box = new THREE.Box3();
      for (const id of change.changed) {
        const view = this.views.get(id);
        if (!view) continue;
        view.startGlow();
        box.union(view.worldBox());
      }
      if (prefs.get().follow && !this.stage.inView(box)) this.stage.frame(this.stage.contentBox());
      this.glow();
      this.ui.get().tool?.refresh(); // what it is about to do now starts from another part
    }
  }

  private glow = () => {
    const now = performance.now();
    let more = false;
    this.views.forEach((view) => { more = view.glow(now) || more; });
    if (more) requestAnimationFrame(this.glow);
    else this.lightSelection();
    this.stage?.invalidate();
  };

  /** The bodies as they are now, without what is lit up on them. */
  async shoot(width?: number) {
    const { stage } = this;
    if (!stage) return "";
    this.views.forEach((view) => { view.selected = false; });
    let picture = Promise.resolve("");
    this.uncut(() => { picture = stage.picture(width); }); // drawn by the time this returns, read a little later
    this.lightSelection();
    return picture;
  }
  private async takePicture() {
    window.clearTimeout(this.pictureTimer);
    const { session, stage } = this;
    if (!this.pictureDue || !session || !stage || session.snapshot.past !== null) return;
    if (!stage.controls.enabled) { // something is being dragged
      this.pictureTimer = window.setTimeout(() => void this.takePicture(), PICTURE_AFTER);
      return;
    }
    this.pictureDue = false;
    await savePicture(session.project, await this.shoot()).catch(() => {}); // a missing picture harms nothing
  }

  // ---- selection ----

  select(selection: Pick[], step: string | null = null) {
    this.ui.set({ selection, step, ...(selection.length && !STAY.includes(this.ui.get().panel) ? { panel: "inspector" as const } : {}), nudge: null });
    this.lightSelection();
  }

  /** Add to the selection, or take away what is already in it. */
  toggle(pick: Pick) {
    const { selection } = this.ui.get();
    const same = (other: Pick) => JSON.stringify(other) === JSON.stringify(pick);
    this.select(selection.some(same) ? selection.filter((other) => !same(other)) : [...selection.filter((other) => other.kind === pick.kind || pick.kind !== "body"), pick]);
  }

  /** A body with all that is in one group with it. */
  whole(id: string): Pick[] {
    const { group } = this.session?.body(id) ?? {}, all = group ? this.session!.snapshot.doc.bodies.filter((body) => body.group === group && body.visible) : [];
    return (all.length ? all.map((body) => body.id) : [id]).map((body) => ({ body, kind: "body" }));
  }

  /** Every body that is shown. */
  selectAll() {
    this.select(this.session?.snapshot.doc.bodies.filter((body) => body.visible).map((body) => ({ body: body.id, kind: "body" })) ?? []);
  }

  lightSelection() {
    const { selection, tool } = this.ui.get();
    if (tool) return tool.light();
    for (const [id, view] of this.views) {
      const own = selection.filter((pick) => pick.body === id);
      view.selected = own.some((pick) => pick.kind === "body");
      view.light("picked", own.flatMap((pick) => (pick.kind === "face" ? [pick.id] : [])), own.flatMap((pick) => (pick.kind === "edge" ? [pick.id] : [])));
    }
    this.stage?.invalidate();
  }

  selectedBody(): Body | null {
    const first = this.ui.get().selection[0];
    return (first && this.session?.body(first.body)) ?? null;
  }
  selectedBodies(): Body[] {
    const ids = new Set(this.ui.get().selection.map((pick) => pick.body));
    return this.session?.snapshot.doc.bodies.filter((body) => ids.has(body.id)) ?? [];
  }
  anyScan() { return this.session?.snapshot.doc.bodies.some((body) => body.visible && scanned(body)) ?? false; }
  /** The STL workshop is open: there is a scanned shape, and nothing else is selected. */
  atWork() { const picked = this.selectedBodies(); return picked.length ? picked.some(scanned) : this.anyScan(); }
  entry(id: string): Entry | undefined {
    return this.session?.snapshot.entries.get(id);
  }
  feature(body: string, id: string): Feature | undefined {
    return this.session?.body(body)?.features?.find((feature) => feature.id === id);
  }

  // ---- commands ----

  openTool(tool: Tool) {
    this.closeTool();
    this.ui.set({ tool, ...(tool.quick ? {} : { panel: "inspector" as const }), dialog: null, menu: null, nudge: null, ...(small.get().on ? { panels: false } : {}) });
    small.set({ tools: false, several: false });
    tool.start();
    this.afterTool.forEach((run) => run());
  }

  /** What Escape does to an open command. What was let go of is being made: it is not thrown away for being pressed too soon. */
  escape() {
    const { tool } = this.ui.get();
    if (tool?.sent) this.setNudge("It is being made. Ctrl+Z takes it back afterwards");
    else this.closeTool();
  }
  /** Leave the open command and throw away what it had not sent. */
  closeTool() {
    const { tool } = this.ui.get();
    if (!tool) return;
    tool.stop();
    this.ui.set({ tool: null, nudge: null, ...(small.get().on ? { panels: false } : {}) });
    this.afterTool.forEach((run) => run());
    this.lightSelection();
  }

  /** The open command has new picks or numbers. */
  toolChanged() {
    this.ui.set({ toolTick: this.ui.get().toolTick + 1 });
  }
  /** The open command has something new to show under the pointer, and nothing else has changed. */
  repaint: () => void = () => {};
  /** Move the selected bodies one step of the grid, as the arrow keys say. False when there is nothing to move. */
  step: (key: string, fine: boolean) => boolean = () => false;
  /** Run with the whole part on show, whatever is cut away now. */
  uncut: (run: () => void) => void = (run) => run();
  /** Fires when a command opens or closes. */
  readonly afterTool = new Set<() => void>();

  showPanel(panel: Panel) {
    this.closeTool();
    small.set({ tools: false });
    this.ui.set({ panel, panels: !(small.get().on && panel === "inspector") }); // there, going back to the inspector is closing the sheet
  }

  /** On a phone: the sizes of what is selected, or the parts and their steps, on a page of their own. */
  showSizes(tree = false) {
    this.closeTool();
    const { selection, step } = this.ui.get();
    if (selection.length && !step) this.select([...new Set(selection.map(({ body }) => body))].map((body) => ({ body, kind: "body" }))); // the sizes are those of the whole part, whatever of it was touched
    small.set({ tools: false, tree });
    this.ui.set({ panel: "inspector", panels: true });
  }

  /** Say why a press did nothing, in the status line. */
  setNudge(text: string, shelf = false) {
    this.ui.set({ nudge: { text, at: Date.now(), shelf }, ...(shelf && !small.get().on ? { panels: true } : {}) });
  }

  // ---- changes ----

  /** Send one op. A refusal is told to the person and gives null; nothing has changed then. */
  async op(op: Op): Promise<OpReply | null> {
    if (!this.session) return null;
    const slow = window.setTimeout(() => this.ui.set({ busy: "Working…" }), 400);
    try {
      const lost = this.lost(), reply = await this.session.op(op), more = this.lost() - lost;
      if (more > 0) this.setNudge(more === 1 ? "One step lost the place it was on. It is marked in the list, where you can give it another." : `${more} steps lost the place they were on. They are marked in the list, where you can give them another.`);
      return reply;
    } catch (error) {
      this.show(); // puts back anything that was moved on screen before the answer came
      this.fail(error);
      return null;
    } finally {
      window.clearTimeout(slow);
      this.ui.set({ busy: null });
    }
  }

  private lost() { return this.session?.snapshot.doc.bodies.flatMap((body) => body.features ?? []).filter((step) => step.lost).length ?? 0; }

  undo = () => this.session?.snapshot.canUndo ? this.op({ op: "undo" }) : null;
  redo = () => this.session?.snapshot.canRedo ? this.op({ op: "redo" }) : null;

  /** Change a feature. The whole of its sizes and place is sent, so it does not matter whether the service merges. */
  updateFeature(body: string, id: string, patch: { params?: Record<string, unknown>; transform?: Feature["transform"]; name?: string; suppressed?: boolean; mode?: string }, label?: string) {
    const feature = this.feature(body, id);
    if (!feature) return Promise.resolve(null);
    return this.op(this.featureOp(body, feature, patch, label));
  }

  /** The op that changes a feature. The service moves what stands on it along. */
  featureOp(body: string, feature: Feature, patch: { params?: Record<string, unknown>; transform?: Feature["transform"]; name?: string; suppressed?: boolean; mode?: string }, label?: string): Op {
    const own = this.session?.body(body), args: Record<string, unknown> = { ...patch, id: feature.id }, params = { ...feature.params, ...patch.params };
    if (patch.params) args.params = params;
    const place = patch.transform ?? (patch.params && own?.features?.[0]?.id === feature.id ? standing(feature, params) : undefined);
    if (place) args.transform = { ...feature.transform, ...place };
    return { op: "feature.update", body, args, label };
  }

  addBody(feature: { type: string; params: Record<string, unknown>; name?: string }, name: string) {
    return this.place({ name, feature }, name);
  }
  /** One of the shapes. */
  addShape(shape: Shape, hole = false) { return this.addLoose(looseOf(shape, hole)); }
  /** A hole goes into the part that is selected, or into the only one there is. */
  addLoose(what: Loose) {
    const solids = this.session?.snapshot.doc.bodies.filter((body) => body.visible && !body.hole) ?? [], into = what.hole ? this.selectedBodies().find((body) => !body.hole) ?? (solids.length === 1 ? solids[0] : undefined) : undefined, view = into && this.views.get(into.id);
    if (!view || this.ui.get().plane) return this.setBeside(what);
    const { min, max } = view.worldBox();
    return this.putDown(what, (box) => { const middle = box.getCenter(new THREE.Vector3()); return { pos: [round((min.x + max.x) / 2 - middle.x), round((min.y + max.y) / 2 - middle.y), round(footOn(max.z, box.max.z - box.min.z, true) - box.min.z)], rot: [0, 0, 0] }; });
  }
  /** On the workplane, beside what is there. */
  setBeside(what: Loose) {
    return this.putDown(what, (box) => {
      const middle = box.getCenter(new THREE.Vector3()), [x, y] = freeSpot(this.around(), box.getSize(new THREE.Vector3())), foot = footOn(0, box.max.z - box.min.z, what.hole, this.ui.get().plane !== null);
      return this.onGround([round(x - middle.x), round(y - middle.y), round(foot - box.min.z)]);
    });
  }
  /** Something new at a place that is known, or that follows from its size. The other half of a joint lies beside it. */
  async putDown(what: Loose, at: Transform | ((box: THREE.Box3) => Transform | null)) {
    const { session } = this;
    if (!session) return null;
    const sized = async (op: Op) => boxOf((await previewOp(session.project, op)).bodies[0]);
    try {
      const box = typeof at === "function" || what.mate ? await sized(what.op()) : null, transform = typeof at === "function" ? at(box!) : at;
      if (!transform) return null;
      const ops = [what.op(transform)], label = `Added ${what.label}${what.hole ? " as a hole" : ""}`;
      if (what.mate) {
        const mate = await sized(what.mate()), beside = placement(transform).multiply(new THREE.Matrix4().makeTranslation(box!.max.x + 5 - mate.min.x, 0, 0));
        ops.push(what.mate(transformOf(beside)));
      }
      const made = await this.op(ops.length === 1 ? { ...ops[0], label } : { op: "batch", args: { ops }, label });
      if (!made) return null;
      this.arrived(made.changed);
      return made.changed[0];
    } catch (error) {
      this.fail(error);
      return null;
    }
  }

  // ---- holes ----

  /** Which solids the holes go into: those that are selected, or all that they stand in. */
  cuts() {
    const now = this.session?.snapshot.doc.bodies.filter((body) => body.visible && this.views.has(body.id)) ?? [], picked = new Set(this.selectedBodies().map((body) => body.id)), some = now.some((body) => body.hole && picked.has(body.id));
    const holes = now.filter((body) => body.hole && (!some || picked.has(body.id))), chosen = some && now.some((body) => !body.hole && !body.locked && picked.has(body.id)), box = (body: Body) => this.views.get(body.id)!.worldBox();
    const cuts = now.filter((body) => !body.hole && !body.locked && (!chosen || picked.has(body.id))).flatMap((body) => {
      const own = box(body), into = holes.filter((hole) => { const both = own.clone().intersect(box(hole)), size = both.getSize(new THREE.Vector3()); return !both.isEmpty() && Math.min(size.x, size.y, size.z) > 1e-3; });
      return into.length ? [{ body, holes: into }] : [];
    });
    return { cuts, using: holes.filter((hole) => cuts.some((cut) => cut.holes.includes(hole))) };
  }
  /** Cuts the holes out, as one step. They stay in the list of steps of what they went into, and Ungroup gives them back. */
  async cutOut(group?: string) {
    const { cuts, using } = this.cuts();
    if (!cuts.length) return this.setNudge("The hole stands in nothing. Slide it into a part first.");
    const args = { ops: [...cuts.map(({ body, holes }) => ({ op: "body.combine", body: body.id, args: { with: holes.map((hole) => hole.id), mode: "cut", keep: true } })), ...using.map((hole) => ({ op: "body.delete", body: hole.id, args: {} })), ...(group ? cuts.map(({ body }) => ({ op: "body.update", body: body.id, args: { group } })) : [])] };
    const made = await this.op({ op: "batch", args, label: `Cut ${using.length === 1 ? using[0].name : `${using.length} holes`} out of ${cuts.length === 1 ? cuts[0].body.name : `${cuts.length} bodies`}` });
    if (!made) return;
    did("hole");
    this.select(cuts.map(({ body }) => ({ body: body.id, kind: "body" })));
  }
  setHole(bodies: Body[], hole: boolean) {
    const ops = bodies.map((body) => ({ op: "body.update" as const, body: body.id, args: { hole } })), label = `Made ${bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`} ${hole ? "a hole" : "solid"}`;
    return this.op(ops.length === 1 ? { ...ops[0], label } : { op: "batch", args: { ops }, label });
  }
  /** Bodies of a group go their own way, and what was cut out or joined comes out again. */
  async ungroup() {
    const bodies = this.selectedBodies(), joined = bodies.filter(holdsOthers), grouped = bodies.filter((body) => body.group), what = bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`;
    const ops = [...grouped.map((body) => ({ op: "body.update", body: body.id, args: { group: null } })), ...(joined.length ? [{ op: "body.apart", body: joined[0].id, args: { with: joined.slice(1).map((body) => body.id) } }] : [])];
    const made = ops.length ? await this.op({ op: "batch", args: { ops }, label: joined.length ? `Took ${what} apart` : `Ungrouped ${what}` }) : null;
    if (made && joined.length) this.select(made.changed.filter((id) => !bodies.some((body) => body.id === id)).map((id) => ({ body: id, kind: "body" })));
  }

  /** A bought part: "library/<category>/<file>", of which the project gets a copy. */
  async addHardware(source: string, name: string) {
    this.ui.set({ busy: `Fetching ${name}…` });
    try {
      return await this.place({ name, source }, name);
    } finally {
      this.ui.set({ busy: null });
    }
  }

  /** A body made by a script. The function it calls is found in the code. */
  addScript(code: string, name: string) {
    return this.place(scripted(code, name), name);
  }

  /** What a model wrote: the new script of a body, or a new body. The project it is for need not be the open one. */
  async addMade(project: string, body: string | null, code: string, name: string, label: string) {
    const session = this.session?.project === project ? this.session : null, send = (op: Op) => (session ? session.op(op) : sendOp(project, op)), what = scripted(code, name);
    const made = await send(body ? { op: "script.set", body, args: { code }, label } : { op: "body.add", args: { ...what, transform: await this.freePlace(project, what) }, label });
    if (session && this.session === session && !body) this.arrived(made.changed);
  }

  /** Every body of a maker, side by side, as one step. On the first screen it gets a project of its own. Refused when the sizes do not go together. */
  async makeThing(maker: Maker, sizes: Sizes) {
    const project = this.session?.project ?? await createProject(maker.label.toLowerCase().replace(/ /g, "-"));
    const what = maker.bodies.filter((body) => shows(body, sizes)).map(({ piece, name, color }) => ({ ...scripted(scriptWith(maker.code, { ...sizes, piece }), name), color, ...(maker.from && { maker: maker.from }) }));
    try {
      const boxes = (await previewOp(project, { op: "batch", args: { ops: what.map((args) => ({ op: "body.add", args })) } })).bodies.map(boxOf), row = new THREE.Box3();
      const beside = boxes.map((box) => { const x = maker.together || row.isEmpty() ? 0 : row.max.x + 10 - box.min.x; row.union(box.clone().translate(new THREE.Vector3(x, 0, 0))); return x; });
      const others = this.session ? this.around() : [], middle = row.getCenter(new THREE.Vector3()), [x, y] = freeSpot(others, row.getSize(new THREE.Vector3()));
      const op: Op = { op: "batch", args: { ops: what.map((args, i) => ({ op: "body.add", args: { ...args, transform: this.onGround([round(x - middle.x + beside[i]), round(y - middle.y), round(-row.min.z)]) } })) }, label: `Made a ${maker.label.toLowerCase()}` };
      if (this.session) return this.arrived((await this.session.op(op)).changed);
      await sendOp(project, op);
    } catch (error) {
      if (!this.session) await manageProject(project, "delete");
      throw error;
    }
    await this.openProject(project);
    this.pictureDue = true;
    window.setTimeout(() => void this.takePicture(), PICTURE_AFTER);
  }

  /** New sizes for all the bodies of a maker, as one step, so that they go on fitting. Bodies that would now stand in each other move apart. */
  async changeMade(maker: Maker, sizes: Sizes, ids: string[]) {
    const { session } = this;
    if (!session) return;
    const codes = ids.map((id) => this.entry(id)?.script?.code ?? ""), wanted = maker.bodies.filter((body) => shows(body, sizes)), kept = (code: string) => wanted.some(({ piece }) => piece === pieceOf(code));
    // A choice can take a body away, or ask for one more: the pointer in a second colour. It comes where the first one stands.
    const gone = ids.filter((_, i) => !kept(codes[i])), more = wanted.filter(({ piece }) => !codes.some((code) => pieceOf(code) === piece)), first = session.body(ids[0])!.transform, base = codeFor(maker, codes[0]);
    const around: Op[] = [...gone.map((id): Op => ({ op: "body.delete", body: id })), ...more.map(({ piece, name, color }): Op => ({ op: "body.add", args: { ...scripted(scriptWith(base, { ...sizes, piece }), name), color, transform: first, ...(maker.from && { maker: maker.from }) } }))];
    ids = ids.filter((id) => !gone.includes(id));
    const ops: Op[] = ids.map((id) => ({ op: "script.set", body: id, args: { code: scriptWith(codeFor(maker, this.entry(id)?.script?.code ?? ""), sizes) } }));
    const { bodies } = await previewOp(session.project, { op: "batch", args: { ops } }), before = ids.map((id) => this.views.get(id)!.worldBox());
    const after = ids.map((id) => boxOf(bodies.find((entry) => entry.id === id)!).applyMatrix4(placement(session.body(id)!.transform)));
    if (!maker.together) after.forEach((box, i) => {
      const inIt = after.slice(0, i).filter((other, k) => other.intersectsBox(box) && !before[k].intersectsBox(before[i]));
      if (!inIt.length) return;
      const by = Math.max(...inIt.map((other) => other.max.x)) + 10 - box.min.x, { pos, rot } = session.body(ids[i])!.transform;
      box.translate(new THREE.Vector3(by, 0, 0));
      ops.push({ op: "body.update", body: ids[i], args: { transform: { pos: [round(pos[0] + by), pos[1], pos[2]], rot } } });
    });
    await session.op({ op: "batch", args: { ops: [...ops, ...around] }, label: `Changed the ${maker.label.toLowerCase()}` });
  }

  /** Add a body on the workplane, beside what is there, and select it. */
  private async place(what: Record<string, unknown>, name: string) {
    if (!this.session) return null;
    try {
      const made = await this.op({ op: "body.add", args: { ...what, transform: await this.freePlace(this.session.project, what) }, label: `Added ${name}` });
      if (!made) return null;
      this.arrived(made.changed);
      return made.changed[0];
    } catch (error) {
      this.fail(error);
      return null;
    }
  }

  /** Where a new body stands on the workplane with room around it. Its size is not known until it is built, so it is built once before. */
  private async freePlace(project: string, what: Record<string, unknown>): Promise<Transform> {
    const box = boxOf((await previewOp(project, { op: "body.add", args: what })).bodies[0]), now = this.session?.project === project ? this.session.snapshot : null;
    const { doc, bodies } = now?.past === null ? { doc: now.doc, bodies: [...now.entries.values()] } : await readDocument(project), entries = new Map(bodies.map((entry) => [entry.id, entry]));
    const laid = now && this.ui.get().plane, others = laid ? this.around() : doc.bodies.filter((body) => body.visible && entries.has(body.id)).map((body) => boxOf(entries.get(body.id)!).applyMatrix4(placement(body.transform)));
    const middle = box.getCenter(new THREE.Vector3()), [x, y] = freeSpot(others, box.getSize(new THREE.Vector3()));
    const pos: Transform["pos"] = [round(x - middle.x), round(y - middle.y), round(-box.min.z)];
    return laid ? this.onGround(pos) : { pos, rot: [0, 0, 0] };
  }

  /** New bodies are selected, and brought into sight. */
  private arrived(ids: string[]) {
    this.select(ids.map((id) => ({ body: id, kind: "body" })));
    const { stage } = this, box = ids.reduce((all, id) => all.union(this.views.get(id)?.worldBox() ?? new THREE.Box3()), new THREE.Box3());
    if (stage && !box.isEmpty() && (this.views.size === ids.length || !stage.inView(box))) stage.frame(stage.contentBox());
  }

  /** Makes a scanned shape so many times as large, from a place that stays. One size step after the other is one step. */
  resizeOp(body: Body, factor: number[], origin: number[], label: string): Op {
    const last = body.features?.at(-1), args = (by: number[]) => ({ factor: by.map((value) => round(value, 9)) });
    if (last?.type !== "resize" || last.suppressed) return { op: "feature.add", body: body.id, args: { type: "resize", params: { ...args(factor), origin: origin.map((value) => round(value)) } }, label };
    return this.featureOp(body.id, last, { params: args(factor.map((by, i) => by * ((last.params.factor as number[] | undefined)?.[i] ?? 1))) }, label);
  }

  /**
   * What stays where it is when a size is typed: the base on the bed, and to the sides the middle, or the side beside
   * a neighbour it would otherwise run into.
   */
  private growsFrom(view: BodyView, axis: 0 | 1 | 2, by: number): Vec3 {
    const keep: Vec3 = [0.5, 0.5, 0], { min, max } = view.localBox, now = view.worldBox();
    if (axis === 2 || by <= 1) return keep;
    const meet = (a: THREE.Box3, b: THREE.Box3) => (["x", "y", "z"] as const).every((k) => Math.min(a.max[k], b.max[k]) - Math.max(a.min[k], b.min[k]) > 0.01);
    const near = [...this.views.values()].filter((other) => other !== view && other.group.visible).map((other) => other.worldBox()).filter((other) => !meet(now, other));
    const free = [0.5, 0, 1].find((stays) => {
      const low = min.clone(), high = max.clone(), more = (max.getComponent(axis) - min.getComponent(axis)) * (by - 1);
      low.setComponent(axis, low.getComponent(axis) - more * stays);
      high.setComponent(axis, high.getComponent(axis) + more * (1 - stays));
      const grown = new THREE.Box3(low, high).applyMatrix4(view.group.matrix);
      return !near.some((other) => meet(grown, other));
    });
    keep[axis] = free ?? 0.5;
    return keep;
  }

  /**
   * How a typed width, depth or height changes a body: through the first feature of a drawn one, or through the one
   * number in a script that equals it. Null when a size can only be read.
   */
  sizeSetter(id: string): ((axis: 0 | 1 | 2) => ((typed: string) => boolean) | undefined) | null {
    const view = this.views.get(id), body = this.session?.body(id);
    if (!view || !body || body.locked || this.session?.snapshot.past !== null) return null;
    const first = body.features?.[0];
    if (body.kind === "features" && first && canResize(first)) {
      const old = sizeOf(first), shown = view.entry.measured.size;
      return (axis) => (Math.abs(old[axis] - shown[axis]) > 0.01 ? undefined : (typed) => {
        const value = parseLength(typed);
        if (value === null || value <= 0) return false;
        const box = view.localBox;
        void this.inSight(() => this.updateFeature(id, first.id, resizeArgs(first, withSize(first, axis, value), this.growsFrom(view, axis, value / shown[axis]), box.min.toArray(), box.max.toArray()), `Set ${["width", "depth", "height"][axis]} to ${typed}`));
        return true;
      });
    }
    if (scanned(body)) return (axis) => (typed) => {
      const value = parseLength(typed), shown = view.entry.measured.size[axis], { min, max } = view.localBox;
      if (value === null || value <= 0 || shown <= 0) return false;
      const factor = [0, 1, 2].map((i) => (i === axis ? value / shown : 1)), keep = this.growsFrom(view, axis, value / shown);
      void this.inSight(() => this.op(this.resizeOp(body, factor, [0, 1, 2].map((i) => min.getComponent(i) + (max.getComponent(i) - min.getComponent(i)) * keep[i]), `Set ${["width", "depth", "height"][axis]} to ${typed}`)));
      return true;
    };
    const sizes = this.entry(id)?.script?.dimensions;
    if (makerId(this.entry(id)?.script?.code)) return null; // changed in its form, together with what it fits
    if (byScript(body) && sizes) {
      return (axis) => {
        const same = sizes.filter((size) => Math.abs(size.value - view.entry.measured.size[axis]) < 0.01);
        const words = [["width", "length"], ["depth", "width", "length"], ["height", "thickness"]][axis];
        const one = same.length === 1 ? same[0] : same.find((size) => words.some((word) => size.name.includes(word)));
        return one && ((typed) => {
          const value = parseLength(typed);
          if (value === null) return false;
          void this.op({ op: "script.set", body: id, args: { dimension: one.name, value: round(value) }, label: `Set ${one.label} to ${typed}` });
          return true;
        });
      };
    }
    return null;
  }

  async duplicate() {
    const bodies = this.selectedBodies();
    if (!bodies.length || !this.session) return;
    // A copy that was moved and is copied again: the next one goes on the same way, so a row or a ring is a few presses.
    const again = this.twins.length === bodies.length && bodies.every((body) => this.twins.some(({ id, was }) => id === body.id && JSON.stringify(was) !== JSON.stringify(body.transform)));
    const on = new Map(again ? bodies.map((body) => { const now = placement(body.transform); return [body.id, transformOf(now.clone().multiply(placement(this.twins.find(({ id }) => id === body.id)!.was).invert()).multiply(now))] as const; }) : []);
    const reply = await this.op(bodies.length === 1 && !again
      ? { op: "body.duplicate", body: bodies[0].id, args: {}, label: `Copied ${bodies[0].name}` }
      : { op: "body.paste", args: { bodies: bodies.map((body) => ({ id: body.id, rev: this.entry(body.id)!.rev, transform: on.get(body.id) ?? body.transform })) }, label: `Copied ${bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`}` }); // copies of a group are a group too
    const made = reply?.bodies.filter((entry) => !bodies.some((body) => body.id === entry.id)).map((entry) => entry.id) ?? [];
    this.twins = made.length === bodies.length ? made.map((id, i) => ({ id, was: bodies[i].transform })) : [];
    if (made.length) this.select(made.map((id) => ({ body: id, kind: "body" })));
  }

  copy(cut = false) {
    const bodies = this.selectedBodies(), { session } = this, views = bodies.flatMap((body) => this.views.get(body.id) ?? []);
    if (!session || !views.length) return;
    const box = views.reduce((all, view) => all.union(view.worldBox()), new THREE.Box3()), what = bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`;
    keepCopied({ project: session.project, bodies: bodies.map((body) => ({ id: body.id, rev: this.entry(body.id)!.rev, transform: body.transform })), low: box.min.toArray(), high: box.max.toArray(), cut });
    if (!cut) return this.setNudge(`Copied ${what}. Paste it here or in another project.`);
    return this.op(bodies.length === 1 ? { op: "body.delete", body: bodies[0].id, args: {}, label: `Cut ${what}` } : { op: "batch", args: { ops: bodies.map((body) => ({ op: "body.delete", body: body.id, args: {} })) }, label: `Cut ${what}` });
  }

  /** Where it stood when there is room, and always the first time after a cut. Otherwise beside what is there. */
  async paste() {
    const what = copied(), { session } = this;
    if (!what || !session) return;
    const box = new THREE.Box3(new THREE.Vector3(...what.low), new THREE.Vector3(...what.high)), others = [...this.views.values()].filter((view) => view.group.visible).map((view) => view.worldBox());
    const back = what.cut && what.project === session.project, middle = box.getCenter(new THREE.Vector3());
    const [x, y] = back || !others.some((other) => other.intersectsBox(box)) ? [middle.x, middle.y] : freeSpot(others, box.getSize(new THREE.Vector3()));
    const bodies = what.bodies.map(({ id, rev, transform: { pos, rot } }) => ({ id, rev, transform: { pos: [round(pos[0] + x - middle.x), round(pos[1] + y - middle.y), pos[2]], rot } }));
    const reply = await this.op({ op: "body.paste", args: { from: what.project, bodies } });
    if (!reply) return;
    if (back) keepCopied({ ...what, cut: false });
    this.arrived(reply.changed);
  }

  /** Hide everything but the selected bodies. */
  showOnly() {
    const picked = this.selectedBodies(), ops = this.session?.snapshot.doc.bodies.filter((body) => body.visible !== picked.includes(body)).map((body) => ({ op: "body.update", body: body.id, args: { visible: !body.visible } })) ?? [];
    return ops.length ? this.op({ op: "batch", args: { ops }, label: `Showed only ${picked.length === 1 ? picked[0].name : `${picked.length} bodies`}` }) : null;
  }

  /** Deletes the step shown in the tree, or takes the sides that were touched away, or else deletes the selected bodies. */
  async deleteSelection() {
    const { step } = this.ui.get(), bodies = this.selectedBodies();
    const feature = step && bodies.length === 1 ? this.feature(bodies[0].id, step) : undefined;
    if (feature && (bodies[0].features?.length ?? 0) > 1) {
      await this.op({ op: "feature.delete", body: bodies[0].id, args: { id: feature.id }, label: `Deleted ${featureName(feature, this.parts)}` });
      return;
    }
    if (!bodies.length) return;
    const { selection } = this.ui.get(), sides = selection.flatMap((pick) => (pick.kind === "face" && pick.body === selection[0].body ? [pick.id] : []));
    if (sides.length === selection.length && !scanned(bodies[0])) return this.takeOff(bodies[0].id, ...sides);
    if (selection.some((pick) => pick.kind !== "body") && !scanned(bodies[0])) return this.setNudge("An edge or a corner cannot be taken away. Click the side beside it, or the whole part");
    await this.op(bodies.length === 1
      ? { op: "body.delete", body: bodies[0].id, args: {}, label: `Deleted ${bodies[0].name}` }
      : { op: "batch", args: { ops: bodies.map((body) => ({ op: "body.delete", body: body.id, args: {} })) }, label: `Deleted ${bodies.length} bodies` });
  }

  async moveBody(id: string, transform: Transform, label?: string) {
    return this.op({ op: "body.update", body: id, args: { transform }, label });
  }

  /** Moves bodies together, by that much in the world. */
  shift(bodies: Body[], by: THREE.Vector3) {
    const ops = bodies.map(({ id, transform: { pos, rot } }) => ({ op: "body.update" as const, body: id, args: { transform: { pos: pos.map((value, axis) => round(value + by.getComponent(axis))), rot } } })), label = `Moved ${bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`}`;
    return this.op(ops.length === 1 ? { ...ops[0], label } : { op: "batch", args: { ops }, label });
  }

  /** The lowest point of a body as it stands now, measured on its shape and not on its box. */
  lowest(view: BodyView, matrix = placement(view.body.transform)) {
    const p = view.data.positions, m = matrix.elements;
    let low = Infinity;
    for (let i = 0; i < p.length; i += 3) low = Math.min(low, m[2] * p[i] + m[6] * p[i + 1] + m[10] * p[i + 2] + m[14]);
    return low;
  }

  /** What bodies are set down on: the workplane, or the ground when it lies on one of them. */
  private floor(views: BodyView[]) {
    const { plane } = this.ui.get(), ground = plane && !views.some((view) => view.id === plane.body) ? this.ground : new THREE.Matrix4();
    return { up: new THREE.Vector3().setFromMatrixColumn(ground, 2), back: ground.invert() };
  }

  /** Several bodies come down together, so that a lid stays on its box. */
  async dropToBed() {
    const views = this.selectedBodies().flatMap((body) => this.views.get(body.id) ?? []), { up, back } = this.floor(views), low = Math.min(...views.map((view) => this.lowest(view, back.clone().multiply(placement(view.body.transform)))));
    const down = views.map(({ id, body: { transform: { pos, rot } } }) => ({ op: "body.update" as const, body: id, args: { transform: { pos: pos.map((value, axis) => round(value - low * up.getComponent(axis))), rot } } }));
    if (down.length) await this.op(down.length === 1 ? { ...down[0], label: `Dropped ${views[0].body.name} to the bed` } : { op: "batch", args: { ops: down }, label: `Dropped ${down.length} bodies to the bed` });
  }

  /** The part closes over a round, a hole or a bump. One side of it is enough. A round or a bevel that is a step of its own goes as that step. */
  async takeOff(body: string, ...faces: string[]) {
    const entry = this.entry(body), target = entry && (faces.length > 1 ? facesTarget(entry, faces) : faceTarget(entry, faces[0])), made = entry?.by?.[faces[0]], step = made && faces.length === 1 ? this.feature(body, made.step) : undefined;
    if (!target) return;
    const done = await this.op(step?.target?.edges?.length === 1 ? { op: "feature.delete", body, args: { id: step.id }, label: `Deleted ${featureName(step, this.parts)}` } : { op: "feature.add", body, args: { type: "without", params: { whole: true }, target } });
    if (done) return this.select([{ body, kind: "body" }]);
    const { notice } = this.ui.get();
    // An answer, and nothing is broken.
    if (notice?.refused) this.ui.set({ notice: { ...notice, tone: "info", hint: "The side stays. To delete the whole part, click it in the list first." } });
  }

  async layFlat(id: string, faceId: string) {
    const view = this.views.get(id), normal = view?.face(faceId)?.normal;
    if (!view || !normal) return;
    const now = placement(view.body.transform), { up, back } = this.floor([view]);
    const down = new THREE.Vector3(...normal).transformDirection(now);
    const centre = view.worldBox().getCenter(new THREE.Vector3());
    const turned = new THREE.Matrix4().makeTranslation(centre).multiply(new THREE.Matrix4().makeRotationFromQuaternion(new THREE.Quaternion().setFromUnitVectors(down, up.clone().negate()))).multiply(new THREE.Matrix4().makeTranslation(centre.clone().negate())).multiply(now);
    turned.premultiply(new THREE.Matrix4().makeTranslation(up.clone().multiplyScalar(-this.lowest(view, back.multiply(turned)))));
    await this.moveBody(id, transformOf(turned), `Laid a face of ${view.body.name} flat`);
  }

  /** From Home the files go into a new project, named after the first one. */
  async openFiles(files: File[]) {
    const old = files.find((file) => /\.skf$/i.test(file.name));
    if (old) return this.openOld(old);
    for (const file of files) if (/\.svg$/i.test(file.name)) await this.openSvg(file); else await this.bringIn(file.name, file.name.replace(/\.\w+$/, ""), (project) => importFile(project, file));
  }

  /** The shapes of an SVG file as a drawing: into the sketch that is open, or on the side that is selected, or where the person says. */
  private async openSvg(file: File) {
    try {
      const [{ MOST_BYTES, readSvg }, { Sketch }] = await Promise.all([import("@/sketch/svg"), import("@/tools/Sketch")]);
      if (file.size > MOST_BYTES) throw new Error("This SVG is larger than 4 MB. Save a simpler one.");
      const svg = readSvg(await file.text());
      if (!this.session) await this.newProject(fileName(file.name));
      if (!this.session) return;
      const open = this.ui.get().tool, tool = open instanceof Sketch ? open : new Sketch();
      if (tool !== open) this.openTool(tool);
      tool.trace(svg);
    } catch (error) { this.fail(error); }
  }

  /** A model of My Things, into the open project or one of its own. */
  openThing({ id, name }: Thing) { return this.bringIn(name, name, (project) => openThing(project, id)); }

  private async bringIn(shown: string, name: string, fetched: (project: string) => Promise<OpReply>) {
    if (!this.session) await this.newProject(fileName(name));
    const { session } = this;
    if (!session) return;
    this.ui.set({ busy: `Opening ${shown}…` });
    try {
      const reply = await session.send(() => fetched(session.project));
      const made = reply.changed.filter((id) => this.views.has(id));
      if (made.length) this.select(made.map((id) => ({ body: id, kind: "body" })));
      this.intoSight(this.views.size === made.length);
      const long = Math.max(...made.map((id) => (scanned(this.session?.body(id)) ? Math.max(...this.entry(id)!.measured.size) : 100))), [least, most] = USUAL;
      if (long < least || long > most) this.ui.set({ dialog: "unit" });
      if (reply.note) this.say(`${reply.note}.`);
    } catch (error) {
      if (error instanceof Refused && error.kind === "heavy") this.ui.set({ heavy: error.reply as Heavy, dialog: "heavy" });
      else this.fail(error);
    }
    this.ui.set({ busy: null });
  }

  /** A scanned shape gets true faces, from a simpler copy. */
  async toCad(body: Body) {
    this.ui.set({ busy: `Turning ${body.name} into a CAD part…` });
    await this.op({ op: "body.to_cad", body: body.id, args: {}, label: `Turned ${body.name} into a CAD part` });
    this.ui.set({ busy: null });
  }

  /** Makes parts that go through each other one. */
  async joinParts(body: Body) {
    this.ui.set({ busy: `Fixing ${body.name}…` });
    await this.op({ op: "feature.add", body: body.id, args: { type: "mend", params: {} }, label: `Fixed ${body.name}` });
    this.ui.set({ busy: null });
  }

  /** What was all in view before a typed size is in view after it. Whoever stands close to one corner stays there. */
  private async inSight(change: () => Promise<unknown>) {
    const { stage } = this, whole = stage?.inView(stage.contentBox());
    await change();
    if (whole) this.intoSight();
  }

  private intoSight(first = false) {
    const box = this.stage?.contentBox();
    if (box && (first || !this.stage?.inView(box))) this.stage?.frame(box);
  }

  /** The lighter copy of a file that has too many triangles, which the service has ready. */
  async openLighter() {
    const { heavy } = this.ui.get();
    if (!heavy) return;
    this.ui.set({ dialog: null, heavy: null, busy: "Opening the lighter copy…" });
    const reply = await this.op({ op: "batch", args: { ops: heavy.steps }, label: heavy.label });
    this.ui.set({ busy: null });
    if (!reply) return;
    this.select(reply.changed.filter((id) => this.views.has(id)).map((id) => ({ body: id, kind: "body" })));
    this.intoSight();
  }

  // ---- earlier versions ----

  /** Show the project as it was after a step; null brings back the present. */
  async look(rev: number | null) {
    this.closeTool();
    this.select([]);
    try {
      await this.session?.look(rev);
    } catch (error) {
      this.fail(error);
    }
  }
  /** Make an earlier version the present one. What came after stays in the list, and can be gone back to. */
  async goBackTo(rev: number) {
    await this.look(null);
    await this.op({ op: "goto", args: { rev } });
  }

  // ---- talk ----

  say(text: string, hint?: string, press?: Notice["press"]) {
    this.ui.set({ notice: { id: ++this.notices, text, hint, press, tone: "info" } });
  }
  fail(error: unknown) {
    this.ui.set({ notice: { id: ++this.notices, ...message(error), tone: "error" } });
  }
  quiet(id: number) {
    if (this.ui.get().notice?.id === id) this.ui.set({ notice: null });
  }

}

const boxOf = ({ measured: { bbox_min, bbox_max } }: Entry) => new THREE.Box3(new THREE.Vector3(...bbox_min), new THREE.Vector3(...bbox_max));

export const round = (value: number, digits = 6) => {
  const factor = 10 ** digits, rounded = Math.round(value * factor) / factor;
  return Object.is(rounded, -0) ? 0 : rounded;
};

export function message(error: unknown): { text: string; hint?: string; refused?: boolean } {
  if (error instanceof Refused) return { text: error.message, hint: error.hint || undefined, refused: true };
  return { text: error instanceof Error ? error.message : String(error) };
}

export const studio = new Studio();
