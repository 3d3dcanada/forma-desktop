// The room that every planned piece will take, as an outline that stands there until the piece itself does.

import * as THREE from "three";
import type { Piece } from "@/doc/talk";
import type { Stage } from "./Stage";

type Box = { group: THREE.Group; lines: THREE.LineDashedMaterial; faces: THREE.MeshBasicMaterial; now: boolean };

export class Ghosts {
  private boxes = new Map<string, Box>();
  private timer = 0;

  constructor(private stage: Stage) {}

  /** `color` for the outlines. The one that is being made breathes, unless `still`. */
  show(pieces: Piece[], color: string, still: boolean) {
    const wanted = new Map(pieces.filter((piece) => piece.state !== "done").map((piece) => [`${piece.name} ${piece.from} ${piece.to}`, piece]));
    for (const [key, box] of this.boxes) if (!wanted.has(key)) { this.drop(box); this.boxes.delete(key); }
    for (const [key, piece] of wanted) {
      let box = this.boxes.get(key);
      if (!box) this.boxes.set(key, (box = this.make(piece)));
      box.now = piece.state === "doing";
      box.lines.color.set(color);
      box.faces.color.set(color);
      this.light(box, 1);
    }
    const room = new THREE.Box3();
    for (const piece of pieces) room.expandByPoint(new THREE.Vector3(...piece.from)).expandByPoint(new THREE.Vector3(...piece.to));
    this.stage.room = room;
    window.clearInterval(this.timer);
    this.timer = 0;
    if (!still && [...this.boxes.values()].some((box) => box.now)) this.timer = window.setInterval(this.breathe, 80);
    this.stage.layGround();
    this.stage.invalidate();
  }

  dispose() {
    window.clearInterval(this.timer);
    this.boxes.forEach((box) => this.drop(box));
    this.boxes.clear();
    this.stage.room = new THREE.Box3();
  }

  private make({ from, to }: Piece): Box {
    const size = to.map((end, i) => Math.max(0.4, Math.abs(end - from[i]))) as [number, number, number], solid = new THREE.BoxGeometry(...size), dash = Math.max(...size) / 40;
    const lines = new THREE.LineDashedMaterial({ transparent: true, dashSize: dash * 1.4, gapSize: dash, depthWrite: false }), faces = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide });
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(solid), lines), group = new THREE.Group();
    group.name = "ghost";
    edges.computeLineDistances();
    group.position.set((from[0] + to[0]) / 2, (from[1] + to[1]) / 2, (from[2] + to[2]) / 2);
    group.add(new THREE.Mesh(solid, faces), edges);
    this.stage.helpers.add(group);
    return { group, lines, faces, now: false };
  }
  private light({ lines, faces, now }: Box, much: number) {
    lines.opacity = now ? 0.35 + 0.65 * much : 0.4;
    faces.opacity = now ? 0.05 + 0.13 * much : 0.025;
  }
  private breathe = () => {
    if (document.hidden) return;
    const much = 0.5 + 0.5 * Math.sin(performance.now() / 320);
    this.boxes.forEach((box) => { if (box.now) this.light(box, much); });
    this.stage.invalidate();
  };
  private drop({ group, lines, faces }: Box) {
    this.stage.helpers.remove(group);
    for (const child of group.children) (child as THREE.Mesh).geometry.dispose();
    lines.dispose();
    faces.dispose();
  }
}
