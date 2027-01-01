// Copies an old project into a new one. Bodies the service already holds come over whole, with all their steps.
// The rest are built again from their sizes, their sketch or their file. What cannot be built exactly comes as
// the triangles that were on screen, and the person is told which bodies those are.

import * as THREE from "three";
import { transformOf } from "@/view/BodyView";
import { adoptProjects, createProject, fetchMesh, importFile, manageProject, readDocument, sendOp } from "../service";
import { edgeTarget } from "../target";
import type { Op, OpReply, Transform, Vec3 } from "../types";
import { piecesOf, type Piece } from "./pieces";
import type { OldShape } from "./read";

type Brought = { project: string; notes: string[] };
const STILL: Transform = { pos: [0, 0, 0], rot: [0, 0, 0] };

export async function bringOver(name: string, shapes: OldShape[], say: (text: string) => void): Promise<Brought> {
  const pieces = piecesOf(shapes);
  // It is built in a project of its own first and then copied in one step, so that undo never shows it half done.
  const bench = await createProject("_opening"), notes = await new Bringer(bench, say).all(pieces).catch(async (error) => { await manageProject(bench, "delete").catch(() => {}); throw error; });
  try {
    const built = (await readDocument(bench)).doc.bodies;
    if (!built.length) throw new Error(notes.join(" ") || "There was nothing in that project.");
    say("Putting it together…");
    const project = await createProject(name.replace(/[^\w-]+/g, "-").replace(/^[-_]+|-+$/g, "").slice(0, 56) || "project");
    const { doc } = await adoptProjects(project, [bench]), ops = built.flatMap(({ color }, i): Op[] => (doc!.bodies[i].color === color ? [] : [{ op: "body.update", body: doc!.bodies[i].id, args: { color } }]));
    if (ops.length) await sendOp(project, { op: "batch", args: { ops }, label: "Gave them their colours" });
    return { project, notes };
  } finally {
    await manageProject(bench, "delete").catch(() => {});
  }
}

class Bringer {
  private readonly last: Op[] = [];
  private readonly rough: string[] = [];
  private readonly lost: string[] = [];

  constructor(private readonly project: string, private readonly say: (text: string) => void) {}

  async all(pieces: Piece[]): Promise<string[]> {
    // A body can go straight in when its project is still there and it only has to be moved.
    const ready: Array<{ piece: Piece; from: string; transform: Transform }> = [], rest: Piece[] = [];
    for (const piece of pieces) {
      if (piece.make?.kind === "adopt") {
        const old = await readDocument(piece.make.project).catch(() => null);
        if (old?.bodies.length === 1) {
          // The old studio took the middle from its triangles, which on a round shape is off by a few hundredths.
          const { bbox_min: low, bbox_max: high } = old.bodies[0].measured, middle = low.map((v, i) => (v + high[i]) / 2) as Vec3;
          if (middle.every((v, i) => Math.abs(v - piece.centre![i]) < 0.1)) piece.centre = middle;
          const fit = split(this.matrix(piece, piece.centre!, piece.base!));
          if (fit.scale === 1 && !fit.mirrored && !fit.shape) { ready.push({ piece, from: piece.make.project, transform: fit.transform }); continue; }
        }
      }
      rest.push(piece);
    }
    if (ready.length) {
      this.say(ready.length === 1 ? "Copying 1 body…" : `Copying ${ready.length} bodies…`);
      try {
        const { doc } = await adoptProjects(this.project, ready.map((one) => one.from), ready.map((one) => one.piece.name.slice(0, 80)), ready.map((one) => one.piece.color), ready.map((one) => one.transform));
        ready.forEach(({ piece }, i) => this.finish(piece, doc!.bodies[i].id));
      } catch {
        rest.unshift(...ready.map((one) => one.piece)); // one of them is refused: take them one at a time to find out which
      }
    }
    for (const [i, piece] of rest.entries()) {
      this.say(`Building ${piece.name}, ${i + 1} of ${rest.length}…`);
      if (!(await this.exact(piece).catch(() => false)) && !(await this.asMesh(piece).catch(() => false))) this.lost.push(piece.name);
    }
    if (this.last.length) await this.send({ op: "batch", args: { ops: this.last } });
    return this.notes(pieces);
  }

  private notes(pieces: Piece[]) {
    const holes = pieces.filter((piece) => piece.hole).map((piece) => piece.name), pictures = pieces.filter((piece) => piece.picture).map((piece) => piece.name);
    return [
      this.rough.length ? `${list(this.rough)} came over as a mesh. ${this.rough.length === 1 ? "It keeps its" : "They keep their"} shape but not ${this.rough.length === 1 ? "its" : "their"} sizes.` : "",
      holes.length ? `${list(holes)} ${holes.length === 1 ? "is a hole" : "are holes"} waiting to be cut. Press Cut It Out.` : "",
      pictures.length ? `The picture on ${list(pictures)} stayed behind.` : "",
      this.lost.length ? `${list(this.lost)} could not be opened. The old project still has ${this.lost.length === 1 ? "it" : "them"}.` : "",
    ].filter(Boolean);
  }

  private async send(op: Op): Promise<OpReply> { return sendOp(this.project, op); }

  /** From the frame a shape is built in to where it stands. */
  private matrix(piece: Piece, centre: Vec3, base: Vec3) {
    return piece.at.clone()
      .multiply(new THREE.Matrix4().makeScale(...(piece.size.map((size, i) => { const s = size / base[i]; return Math.abs(s - 1) < 1e-3 ? 1 : s; }) as Vec3)))
      .multiply(new THREE.Matrix4().makeTranslation(-centre[0], -centre[1], -centre[2]));
  }

  private async exact(piece: Piece): Promise<boolean> {
    const { make } = piece;
    if (!make) return false;
    const reply = await this.build(piece);
    if (!reply) return false;
    const made = reply.changed.map((id) => reply.bodies.find((body) => body.id === id)!), box = new THREE.Box3();
    for (const { measured } of made) box.union(new THREE.Box3(new THREE.Vector3(...measured.bbox_min), new THREE.Vector3(...measured.bbox_max)));
    const centre = piece.centre ?? (box.getCenter(new THREE.Vector3()).toArray() as Vec3), base = piece.base ?? (box.getSize(new THREE.Vector3()).toArray() as Vec3);
    const matrix = this.matrix(piece, centre, base), fit = split(matrix);
    for (const { id } of made) {
      const body = reply.doc!.bodies.find((one) => one.id === id)!, only = body.features?.length === 1 && !Object.keys(body.features[0].transform ?? {}).length ? body.features[0] : null;
      if (fit.shape || (fit.scale !== 1 && !(only || body.kind === "import")) || (fit.mirrored && body.kind === "script")) {
        // Stretched or skewed: no step does that, so its triangles are stretched instead.
        const { positions, index } = await fetchMesh(this.project, id, { rev: made.find((one) => one.id === id)!.rev });
        await this.send({ op: "body.delete", body: id });
        const flat = new Float32Array(index.length * 3);
        index.forEach((from, i) => flat.set(positions.subarray(from * 3, from * 3 + 3), i * 3));
        await this.stl(piece, flat, matrix);
        continue;
      }
      // A mirror goes through the body's own origin, so `split` leaves the rest a plain move and turn.
      if (fit.mirrored) await this.send({ op: "feature.add", body: id, args: { type: "mirror", params: { origin: [0, 0, 0], normal: [1, 0, 0], combine: false } } });
      if (fit.scale !== 1) {
        const step = only ?? (await readDocument(this.project)).doc.bodies.find((one) => one.id === id)?.features?.[0];
        if (!step) return false;
        await this.send({ op: "feature.update", body: id, args: { id: step.id, transform: { scale: fit.scale } } });
      }
      this.finish(piece, id, fit.transform);
    }
    return true;
  }

  private async build(piece: Piece): Promise<OpReply | null> {
    const common = { name: piece.name.slice(0, 80), color: piece.color, transform: STILL }, make = piece.make!;
    if (make.kind === "file") return importFile(this.project, new File([make.file.bytes as BlobPart], make.file.name));
    if (make.kind === "script") return this.send({ op: "body.add", args: { ...common, script: make.code, entry: "gen_step" } });
    if (make.kind === "text") {
      // Letters are as wide as their typeface makes them: build once to find out, then choose the height that fits.
      const added = (letter_height: number, font: string): Op => ({ op: "body.add", args: { ...common, feature: { type: "text", params: { ...make.params, letter_height, font } } } });
      const tried = (font: string) => sendOp(this.project, { ...added(10, font), preview: true } as Op).then(({ bodies }) => ({ font, size: bodies[0].measured.size }));
      const { font, size } = await tried("plain").catch(() => tried("mono")); // which has more alphabets
      piece.size = piece.base = [1, 1, 1];
      return this.send(added(Math.round(1e4 * 10 * Math.min(make.fit.width / size[0], make.fit.depth / size[1])) / 1e4, font));
    }
    if (make.kind === "feature") {
      const reply = await this.send({ op: "body.add", args: { ...common, feature: { type: make.type, params: make.params } } });
      if (!make.round) return reply;
      const [body] = reply.bodies;
      return this.send({ op: "feature.add", body: body.id, args: { type: "fillet", params: { size: make.round }, target: edgeTarget(body, body.edges.map((edge) => edge.id)) } });
    }
    const copied = await adoptProjects(this.project, [make.project], [common.name], [common.color], [STILL]).catch(() => null);
    if (copied) return copied;
    // Its project is gone, but the old studio kept a list of its steps.
    const [first, ...steps] = make.features as Array<{ type: string; params: Record<string, unknown>; transform?: Record<string, unknown>; mode?: string; target?: Record<string, unknown> | null }>;
    if (!first) return null;
    const given = ({ type, params, transform }: typeof first) => ({ type, params, ...(transform && Object.keys(transform).length ? { transform } : {}) });
    let reply = await this.send({ op: "body.add", args: { ...common, feature: given(first) } });
    const id = reply.changed[0];
    try {
      for (const step of steps) reply = await this.send({ op: "feature.add", body: id, args: { ...given(step), ...(step.mode ? { mode: step.mode } : {}), ...(step.target ? { target: step.target } : {}) } });
    } catch {
      await this.send({ op: "body.delete", body: id });
      return null;
    }
    return reply;
  }

  private async asMesh(piece: Piece): Promise<boolean> {
    if (!piece.mesh) return false;
    await this.stl(piece, await piece.mesh(), this.matrix(piece, [0, 0, 0], piece.base ?? piece.size));
    return true;
  }

  /** Bring triangles in at the size they stand in, and leave only the move and the turn to the body. */
  private async stl(piece: Piece, flat: Float32Array, matrix: THREE.Matrix4) {
    const { transform, turn } = split(matrix), inner = turn.clone().invert().multiply(matrix), point = new THREE.Vector3();
    const count = flat.length / 9, flip = matrix.determinant() < 0, bytes = new Uint8Array(84 + count * 50), view = new DataView(bytes.buffer);
    view.setUint32(80, count, true);
    for (let i = 0; i < count; i++) for (let corner = 0; corner < 3; corner++) {
      const from = (i * 3 + (flip ? 2 - corner : corner)) * 3;
      point.set(flat[from], flat[from + 1], flat[from + 2]).applyMatrix4(inner);
      [point.x, point.y, point.z].forEach((value, axis) => view.setFloat32(84 + i * 50 + 12 + corner * 12 + axis * 4, value, true));
    }
    const reply = await importFile(this.project, new File([bytes], `${piece.name}.stl`));
    this.rough.push(piece.name);
    for (const id of reply.changed) this.finish(piece, id, transform);
  }

  /** What is left to say about a body once it is built. It is all sent as one step at the end. */
  private finish(piece: Piece, body: string, transform?: Transform) {
    this.last.push({ op: "body.update", body, args: { name: piece.name.slice(0, 80), color: piece.color, visible: !piece.hidden, locked: piece.locked, ...(piece.hole && { hole: true }), ...(transform ? { transform } : {}) } });
  }
}

const list = (names: string[]) => (names.length === 1 ? names[0] : names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

/** Take a matrix apart. `shape` is true when it stretches more one way than another, which a body cannot do. */
export function split(matrix: THREE.Matrix4): { transform: Transform; turn: THREE.Matrix4; scale: number; mirrored: boolean; shape: boolean } {
  const x = new THREE.Vector3(), y = new THREE.Vector3(), z = new THREE.Vector3();
  matrix.extractBasis(x, y, z);
  const mirrored = matrix.determinant() < 0, lengths = [x.length(), y.length(), z.length()], scale = (lengths[0] + lengths[1] + lengths[2]) / 3;
  if (mirrored) x.negate();
  const shape = lengths.some((length) => Math.abs(length / scale - 1) > 1e-4) || [x.dot(y), y.dot(z), z.dot(x)].some((dot) => Math.abs(dot) > 1e-4 * scale * scale);
  // For a skewed one any turn close to it will do; the triangles carry the rest.
  x.normalize();
  z.crossVectors(x, y).normalize();
  y.crossVectors(z, x);
  const turn = new THREE.Matrix4().makeBasis(x, y, z).setPosition(new THREE.Vector3().setFromMatrixPosition(matrix));
  return { transform: transformOf(turn), turn, scale: Math.abs(scale - 1) < 1e-4 ? 1 : scale, mirrored, shape };
}
