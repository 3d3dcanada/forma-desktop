// Measuring by picking. One thing gives its own sizes, a second one what lies between the two. Every number comes from the
// exact form the service gives, not from the mesh on screen.

import * as THREE from "three";
import type { Dim } from "@/view/Dims";
import type { Mark } from "@/view/Marks";
import type { Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import type { BodyView } from "@/view/BodyView";
import { between, sizes, thickness, type Reading } from "@/measure/measure";
import { edgeShape, faceShape, formOf, placed, pointShape, type Shape } from "@/measure/shape";
import { scanned } from "@/ui/scan";
import { studio, type Pick } from "@/ui/studio";
import { formatAngle, formatArea, formatLength } from "@/ui/units";
import { Tool } from "./Tool";

const CORNER = 10; // CSS pixels around the end of an edge that mean the corner

export const readingText = ({ kind, value, about, id }: Reading) => `${about ? "about " : ""}${id === "diameter" ? "Ø " : id === "radius" ? "R " : ""}${kind === "length" ? formatLength(value, { digits: 3 }) : kind === "angle" ? formatAngle(value) : formatArea(value)}`;

export class Measure extends Tool {
  readonly id = "measure";
  readonly title = "Measure";
  readonly live = true;
  readonly edges = true;
  most = 2;
  readings: Reading[] = [];
  private spots = new Map<string, THREE.Vector3>(); // where each pick was clicked, on its body
  private lit: Pick | null = null;
  private shapes = new WeakMap<object, Map<string, Shape>>();

  prompt() {
    const { length } = this.state.get().picks;
    return length === 0 ? "Click a face, an edge or a corner to measure it" : length === 1 ? "Click a second one for what lies between them" : "Click something else to start again";
  }
  fields() { return []; }
  op() { return null; }
  near() { return []; } // its card holds a table, and stands out of the way
  takes(pick: Pick) { return pick.kind !== "body"; }

  want(hit: Hit): Pick | null {
    const body = hit.view.id;
    if (hit.edge) {
      const { stage } = studio, edge = hit.view.edge(hit.edge), at = stage?.project(hit.point);
      if (stage && at && edge && !edge.closed) for (const end of ["start", "end"] as const) {
        const spot = edge[end] && stage.project(new THREE.Vector3(...edge[end]).applyMatrix4(hit.view.group.matrix));
        if (spot && Math.hypot(spot.x - at.x, spot.y - at.y) < CORNER) return { body, kind: "point", id: `${edge.id}:${end}` };
      }
      return { body, kind: "edge", id: hit.edge };
    }
    if (hit.face) return { body, kind: "face", id: hit.face };
    // A scanned shape has no faces to measure: the place itself counts, and what lies behind it.
    return scanned(hit.view.body) ? { body, kind: "point", id: `at:${hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert()).toArray().map((value) => value.toFixed(4)).join()}` } : null;
  }
  get mode(): PointerMode {
    return {
      ...super.mode,
      click: (pick, _, hit) => { if (pick && hit) { this.spots.set(name(pick), hit.point.clone().applyMatrix4(hit.view.group.matrix.clone().invert())); this.click(pick); } },
      move: (hit) => {
        const over = hit && this.want(hit), next = over?.kind === "point" ? over : null;
        if ((next && name(next)) === (this.lit && name(this.lit))) return;
        this.lit = next;
        studio.toolChanged();
      },
    };
  }
  click(pick: Pick) {
    const { picks } = this.state.get();
    this.setPicks(picks.length === 1 && name(picks[0]) !== name(pick) ? [picks[0], pick] : picks.some((other) => name(other) === name(pick)) ? picks.filter((other) => name(other) !== name(pick)) : [pick]);
  }
  setPicks(picks: Pick[]) {
    super.setPicks(picks);
    this.read();
  }
  drop() { this.setPicks([]); }

  /** Work the numbers out again: for other picks, or because a body changed under them. */
  read() {
    const { picks } = this.state.get(), shapes = picks.map((pick) => this.shape(pick));
    this.readings = shapes.some((shape) => !shape) ? [] : shapes.length === 2 ? between(shapes[0]!, shapes[1]!) : shapes.length === 1 ? [...sizes(shapes[0]!), ...this.wall(picks[0])] : [];
    studio.toolChanged();
  }

  /** The exact shape of a pick, where its body stands. */
  private shape(pick: Pick): Shape | null {
    const view = studio.views.get(pick.body);
    if (!view || pick.kind === "body") return null;
    const own = this.own(view, pick);
    return own && placed(own, view.group.matrix);
  }
  private own(view: BodyView, pick: Exclude<Pick, { kind: "body" }>): Shape | null {
    let known = this.shapes.get(view.data);
    if (!known) this.shapes.set(view.data, (known = new Map()));
    const old = known.get(name(pick));
    if (old) return old;
    let made: Shape | null = null;
    if (pick.kind === "point") {
      const [id, end] = pick.id.split(":"), at = id === "at" ? end.split(",").map(Number) : view.edge(id)?.[end as "start" | "end"];
      made = at ? pointShape(new THREE.Vector3().fromArray(at)) : null;
    } else if (pick.kind === "edge") {
      const edge = view.edge(pick.id);
      made = edge ? edgeShape(edge, view.edgePoints(pick.id)) : null;
    } else {
      const face = view.face(pick.id), part = view.data.faces.find((one) => one.id === pick.id);
      if (face && part) {
        const { positions, index } = view.data, corners = new Float32Array(part.count * 9);
        for (let i = 0; i < part.count * 3; i += 1) for (let n = 0; n < 3; n += 1) corners[i * 3 + n] = positions[index[part.first * 3 + i] * 3 + n];
        made = faceShape(face, corners, view.entry.edges.flatMap((edge) => this.own(view, { body: view.id, kind: "edge", id: edge.id }) ?? []));
      }
    }
    if (made) known.set(name(pick), made);
    return made;
  }

  /** How thick the part is behind the place that was clicked. */
  private wall(pick: Pick): Reading[] {
    const view = studio.views.get(pick.body), clicked = this.spots.get(name(pick)), face = pick.kind === "face" ? view?.face(pick.id) : undefined;
    if (view && clicked && scanned(view.body)) {
      const way = view.outwardNear(clicked).normalize().negate(), hit = view.behind(clicked, way);
      return hit ? [{ id: "wall", name: "Wall thickness", kind: "length", value: clicked.distanceTo(hit.at), from: clicked.clone().applyMatrix4(view.group.matrix), to: hit.at.clone().applyMatrix4(view.group.matrix) }] : [];
    }
    if (!view || !clicked || !face) return [];
    const form = formOf(face), on = form ? form(clicked) : clicked, inward = view.inwardAt(on, face.id);
    if (!inward) return [];
    if (form) { // the exact way in, on the side the mesh says
      const step = form(on.clone().addScaledVector(inward, 0.01)).sub(on.clone().addScaledVector(inward, 0.01));
      if (step.length() > 1e-6) inward.copy(step.normalize().multiplyScalar(Math.sign(step.dot(inward)) || 1));
    }
    const hit = view.behind(on, inward);
    if (!hit) return [];
    const other = view.face(hit.face), wall = thickness(on, inward, { at: hit.at, form: other ? formOf(other) : null });
    return [{ ...wall, from: wall.from!.applyMatrix4(view.group.matrix), to: wall.to!.applyMatrix4(view.group.matrix) }];
  }

  dims(): Dim[] {
    // One line on the part: the one the big number is about. A second would lie across it.
    const reading = this.readings.find(({ from, to }) => from && to && from.distanceTo(to) > 1e-4);
    if (!reading) return [];
    // Of something round, and into a wall, the number stands beside it, so that it does not hide what it measures.
    const beyond = ["diameter", "radius", "wall"].includes(reading.id), way = reading.to!.clone().sub(reading.from!), away = beyond ? way.cross(Math.abs(way.z) > 0.9 * way.length() ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 0, 1)).normalize() : new THREE.Vector3();
    return [{ id: "measure", name: reading.name, from: reading.from!, to: reading.to!, away, gap: 0, beyond, text: readingText(reading) }];
  }
  marks(): Mark[] {
    const points = [...this.state.get().picks.filter((pick) => pick.kind === "point").map((pick) => ({ pick, on: true })), ...(this.lit ? [{ pick: this.lit, on: false }] : [])];
    return points.flatMap(({ pick, on }) => { const shape = this.shape(pick); return shape ? [{ at: shape.middle, way: null, radius: 6, on }] : []; });
  }
  async ok() { studio.closeTool(); }
}

const name = (pick: Pick) => JSON.stringify(pick);
