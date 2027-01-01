// What a command does that puts something on a flat face: a click says where, the thing can be dragged, and its distance
// to two edges is shown and can be typed.

import * as THREE from "three";
import type { Feature, Vec3 } from "@/doc/types";
import { prefs } from "@/ui/prefs";
import { scanned } from "@/ui/scan";
import { studio, type Pick } from "@/ui/studio";
import { formatLength, parseLength } from "@/ui/units";
import { transformOf } from "@/view/BodyView";
import type { Dim } from "@/view/Dims";
import type { Mark } from "@/view/Marks";
import { pick as pickAt, type Hit } from "@/view/picking";
import { away, axes, flat, flatAt, foot, guides, meet, snapped, tangent, type Flat } from "@/view/plane";
import type { PointerMode } from "@/view/Pointer";
import { directionOf } from "@/view/resize";
import { Tool, type Edit } from "./Tool";

const ROUND = "o1.f1"; // the free form of a scanned shape
const CATCH = 9, NEAR = 12; // CSS pixels
const mm = (value: number) => Math.round(value * 1e4) / 1e4;

export abstract class OnFace extends Tool {
  most = 1;
  protected face: Flat | null = null;
  protected spots: THREE.Vector3[] = [];
  protected at = -1;
  /** Whether a click beside what is there puts another one. Otherwise it goes there itself. */
  protected abstract get several(): boolean;

  constructor(values: Record<string, unknown>, edit: Edit | null) {
    super(values, edit);
    if (!edit || edit.again) return;
    const view = studio.views.get(edit.body), pos = edit.feature.transform?.pos ?? [0, 0, 0];
    this.face = view ? flatAt(view, pos, new THREE.Vector3(0, 0, 1).transformDirection(directionOf(edit.feature))) : null;
    this.spots = [new THREE.Vector3(...pos)];
    this.at = 0;
  }

  start() {
    super.start();
    const pick = this.state.get().picks[0];
    if (!pick || this.edit) return;
    this.face = pick.kind === "face" ? flat(studio.views.get(pick.body)!, pick.id) : null;
    if (this.face) this.put(this.face.centre.clone()); // the face was picked first: begin in its middle
  }

  takes(pick: Pick) { return pick.kind === "face" && Boolean(studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane"); }
  /** A flat face, and on a scanned shape every place there is. */
  want(hit: Hit): Pick | null {
    if (this.placed || !this.mine(hit)) return null;
    const id = hit.face ?? (scanned(hit.view.body) ? ROUND : null), pick: Pick | null = id ? { body: hit.view.id, kind: "face", id } : null;
    return pick && (id === ROUND || this.takes(pick)) ? pick : null;
  }
  /** The ground at a hit. */
  private ground(hit: Hit): Flat | null {
    const at = hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert());
    return hit.face ? flat(hit.view, hit.face) : tangent(hit.view, ROUND, at, hit.normal, Math.max(1, Math.min(...this.reach())));
  }

  /** Its own X and Y on the face. */
  protected ways(face: Flat): [THREE.Vector3, THREE.Vector3] { return axes(face.normal); }
  /** How far it goes from its middle, along those two. */
  protected abstract reach(): [number, number];
  /** Whether a point that far from its middle is on it. */
  protected abstract covers(x: number, y: number): boolean;

  protected place(spot: THREE.Vector3): NonNullable<Feature["transform"]> {
    const [u, w] = this.ways(this.face!), { rot } = transformOf(new THREE.Matrix4().makeBasis(u, w, this.face!.normal));
    return { pos: spot.toArray().map(mm) as Vec3, rot: { x: rot[0], y: rot[1], z: rot[2] } };
  }

  /** The preview is what counts, so the face is not tinted over it. */
  light() {
    super.light();
    if (this.spots.length) studio.views.forEach((view) => view.light("picked", [], []));
  }

  /** Beside the whole face while something is being put on it, beside the thing itself when it is there already. */
  near() {
    const { face, edit } = this;
    if (!edit || !face) return super.near();
    const [u, w] = this.ways(face), [x, y] = this.reach();
    return this.spots.flatMap((spot) => [-x, x].flatMap((a) => [-y, y].map((b) => spot.clone().addScaledVector(u, a).addScaledVector(w, b).applyMatrix4(face.view.group.matrix))));
  }

  protected put(spot: THREE.Vector3) {
    if (this.several) this.spots.push(spot);
    else this.spots = [spot];
    this.at = this.spots.length - 1;
    this.light();
    this.refresh();
  }

  get mode(): PointerMode {
    return {
      edges: false,
      want: (hit) => this.want(hit),
      plain: (pick) => pick.kind === "face" && (pick.id === ROUND || pick.id === this.face?.id && pick.body === this.face.view.id),
      click: (pick, _, hit) => {
        if (!pick || !hit || pick.kind !== "face") return;
        if (this.face?.view.id !== pick.body || this.face.id !== pick.id || pick.id === ROUND) { // another face starts again: one command, one direction
          this.spots = [];
          this.setPicks([pick]);
          this.face = this.ground(hit);
        }
        if (this.face) this.put(this.catch(hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert())));
      },
      press: (event) => this.grab(event),
    };
  }

  /** Brought by the pointer, off the shelf: it lies on the flat side it is over. False when there is none. */
  carry(x: number, y: number, free = false): boolean {
    const hit = studio.stage && pickAt(studio.stage, studio.views.values(), x, y, { edges: false }), pick = hit && !studio.session?.body(hit.view.id)?.locked ? this.want(hit) : null;
    if (!hit || pick?.kind !== "face") {
      if (this.spots.length) { this.spots = []; this.face = null; this.setPicks([]); }
      return false;
    }
    if (this.face?.view.id !== pick.body || this.face.id !== pick.id || pick.id === ROUND) { this.spots = []; this.face = this.ground(hit); this.setPicks([pick]); }
    if (!this.face) return false;
    this.spots = [this.catch(hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert()), free)];
    this.at = 0;
    this.light();
    this.moved();
    return true;
  }

  /** It has been dragged. */
  protected moved() { this.refresh(); }

  private catch(point: THREE.Vector3, free = false) {
    const { stage } = studio, { snap, grid } = prefs.get(), face = this.face!;
    if (!stage || free) return point;
    return snapped(face, point, snap ? grid : 0, CATCH * stage.pixelSize(point.clone().applyMatrix4(face.view.group.matrix)));
  }

  /** A press on something that is not made yet takes hold of it. */
  private grab(event: PointerEvent) {
    const { stage } = studio, { face } = this;
    if (!stage || !face) return false;
    const rect = stage.host.getBoundingClientRect(), { matrix } = face.view.group, [u, w] = this.ways(face);
    const normal = face.normal.clone().transformDirection(matrix), plane = new THREE.Plane().setFromNormalAndCoplanarPoint(normal, face.centre.clone().applyMatrix4(matrix)), back = matrix.clone().invert();
    const under = (at: PointerEvent) => stage.ray(at.clientX, at.clientY).ray.intersectPlane(plane, new THREE.Vector3())?.applyMatrix4(back);
    const start = under(event);
    const found = this.spots.findIndex((spot) => {
      const at = stage.project(spot.clone().applyMatrix4(matrix)), off = start?.clone().sub(spot);
      return Math.hypot(at.x + rect.left - event.clientX, at.y + rect.top - event.clientY) < NEAR || Boolean(off && this.covers(off.dot(u), off.dot(w)));
    });
    if (found < 0) return false;
    this.at = found;
    studio.toolChanged();
    const held = this.spots[found].clone();
    const move = (next: PointerEvent) => {
      if (face.round) { // it stays on the surface, which turns under it
        if (Math.hypot(next.clientX - event.clientX, next.clientY - event.clientY) < 3) return;
        const hit = pickAt(stage, [face.view], next.clientX, next.clientY, { edges: false });
        if (!hit) return;
        this.face = this.ground({ ...hit, face: null });
        this.spots = [this.face!.centre.clone()];
        return this.moved();
      }
      const to = under(next);
      if (!to || !start || (Math.hypot(next.clientX - event.clientX, next.clientY - event.clientY) < 3 && this.spots[found].equals(held))) return;
      this.spots[found] = this.catch(held.clone().add(to).sub(start), next.altKey);
      this.moved();
    };
    const end = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", end); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    return true;
  }

  /** The distances of the one that was touched last. */
  dims(): Dim[] {
    const { face } = this, spot = this.spots[this.at];
    return face && spot ? distances(face, spot, (to) => { this.spots[this.at] = to; this.refresh(); }) : [];
  }

  marks(): Mark[] {
    const { face } = this;
    if (!face) return [];
    const { matrix } = face.view.group, way = face.normal.clone().transformDirection(matrix);
    return this.spots.map((spot, i) => ({ at: spot.clone().applyMatrix4(matrix), way, on: i === this.at, ...this.drawn(face) }));
  }
  /** What stands for it on the face until the preview is there. */
  protected abstract drawn(face: Flat): { radius: number; frame?: Mark["frame"] };
}

/** How far a point is from two edges, drawn on the face. A typed distance moves the point and keeps the other one. */
export function distances(face: Flat, spot: THREE.Vector3, move?: (to: THREE.Vector3) => void): Dim[] {
  const by = guides(face, spot), { matrix } = face.view.group;
  return by.flatMap((line, i): Dim[] => {
    const far = away(face, line, spot);
    if (Math.abs(far) < 1e-6) return [];
    const from = foot(face, line, spot).applyMatrix4(matrix), to = spot.clone().applyMatrix4(matrix);
    return [{
      id: `from-${i}`, name: line.edge ? "Distance to the edge" : "Distance to the middle", from, to, beyond: true, away: line.along.clone().transformDirection(matrix), text: formatLength(Math.abs(far)),
      set: move && ((typed) => {
        const value = parseLength(typed);
        if (value === null || value < 0) return false;
        const both = by.map((one, k) => (k === i ? Math.sign(far) * value : away(face, one, spot))) as [number, number];
        move(meet(face, by, both));
        return true;
      }),
    }];
  });
}
