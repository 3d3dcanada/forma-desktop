// A drawing on its sheet, laid over the part: lines by colour, points, filled areas, the small signs of the rules, and
// a word beside the pointer that says what it has caught on.

import * as THREE from "three";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import type { XY } from "@/sketch/model";
import type { Stage } from "./Stage";

export type Tone = "loose" | "set" | "part" | "helper" | "picked" | "hover" | "guide" | "bad";
type Stroke = { path: XY[]; tone: Tone };
export type Sign = { id: string; at: XY; beside: XY; text: string; name: string; on: boolean; press: () => void };
/** A picture to draw over: its middle and its size on the sheet, in mm. */
export type SheetPicture = { image: HTMLImageElement; x: number; y: number; width: number; height: number };
export type SheetScene = {
  frame: THREE.Matrix4; // from the sheet to the world
  strokes: Stroke[];
  dots: Array<{ at: XY; tone: Tone }>;
  fills: Array<{ outer: XY[]; holes: XY[][]; on: boolean }>;
  signs: Sign[];
  /** What a click goes through to the sheet under it: the signs while something is drawn, the sizes too in the middle of a shape. */
  through: "" | "signs" | "labels";
  /** Rings that say: look here. */
  marks: XY[];
  word: { at: XY; text: string } | null;
  /** Half the size of a thin veil over the part, so that lines of any colour can be read on it, or 0. */
  paper: number;
  picture: SheetPicture | null;
};
type SheetColors = Record<"loose" | "set" | "part" | "picked" | "bad" | "paper", string>;

const TONES: Record<Tone, { width: number; dash?: [number, number]; color: Exclude<keyof SheetColors, "paper">; order: number }> = {
  part: { width: 1.5, color: "part", order: 0 }, helper: { width: 1.5, dash: [6, 5], color: "part", order: 1 }, guide: { width: 1, dash: [2, 4], color: "picked", order: 2 },
  loose: { width: 2.5, color: "loose", order: 3 }, set: { width: 2.5, color: "set", order: 4 }, hover: { width: 5, color: "picked", order: 5 }, picked: { width: 4, color: "picked", order: 6 }, bad: { width: 3, color: "bad", order: 7 },
};
const NAMES = Object.keys(TONES) as Tone[], RING = 9; // CSS pixels

export class Sheet {
  private group = new THREE.Group();
  private strokes = new Map<Tone, LineSegments2>();
  private dots: THREE.Points;
  private fill: THREE.Mesh;
  private paper = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.55, depthTest: false, side: THREE.DoubleSide }));
  private under = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.6, depthTest: false, side: THREE.DoubleSide }));
  private rings: THREE.LineSegments;
  private scene: SheetScene | null = null;
  private signs = new Map<string, HTMLButtonElement>();
  private word = document.createElement("div");
  private stop: () => void;
  private tints = Object.fromEntries(NAMES.map((tone) => [tone, new THREE.Color()])) as Record<Tone, THREE.Color>;

  constructor(private stage: Stage) {
    for (const tone of NAMES) {
      const { width, dash, order } = TONES[tone];
      const line = new LineSegments2(new LineSegmentsGeometry().setPositions([0, 0, 0, 0, 0, 0]), new LineMaterial({ linewidth: width, depthTest: false, transparent: true, dashed: Boolean(dash), dashSize: dash?.[0] ?? 1, gapSize: dash?.[1] ?? 0 }));
      line.renderOrder = 6 + order * 0.1;
      line.frustumCulled = false;
      this.strokes.set(tone, line);
    }
    this.dots = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ size: 7, sizeAttenuation: false, vertexColors: true, depthTest: false, transparent: true }));
    this.fill = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.22, depthTest: false, side: THREE.DoubleSide }));
    this.rings = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ depthTest: false, transparent: true }));
    this.paper.renderOrder = 4.9;
    this.paper.matrixAutoUpdate = false;
    this.under.renderOrder = 4.95;
    this.under.matrixAutoUpdate = false;
    this.fill.renderOrder = 5;
    this.dots.renderOrder = 7;
    this.rings.renderOrder = 8;
    for (const item of [this.dots, this.fill, this.rings]) item.frustumCulled = false;
    this.group.add(this.paper, this.under, this.fill, ...this.strokes.values(), this.dots, this.rings);
    this.group.visible = false;
    stage.helpers.add(this.group);
    this.word.className = "catch";
    this.word.hidden = true;
    stage.labels.appendChild(this.word);
    this.stop = stage.onFrame(() => this.place());
  }

  dispose() {
    this.stop();
    this.lay(null, new THREE.Matrix4());
    this.set(null);
    this.word.remove();
    this.stage.helpers.remove(this.group);
    this.group.children.forEach((child) => (child as THREE.Mesh).geometry.dispose());
  }

  set colors(colors: SheetColors) {
    for (const tone of NAMES) { this.tints[tone].set(colors[TONES[tone].color]); this.strokes.get(tone)!.material.color.copy(this.tints[tone]); }
    this.paper.material.color.set(colors.paper);
    (this.fill.material as THREE.MeshBasicMaterial).color.set(colors.picked);
    (this.rings.material as THREE.LineBasicMaterial).color.set(colors.bad);
    this.set(this.scene);
  }

  set(scene: SheetScene | null) {
    this.scene = scene;
    this.group.visible = Boolean(scene);
    const signs = scene?.signs ?? [];
    this.stage.labels.dataset.through = scene?.through ?? "";
    for (const [id, sign] of this.signs) if (!signs.some((one) => one.id === id)) { sign.remove(); this.signs.delete(id); }
    this.word.hidden = !scene?.word;
    this.stage.invalidate();
    if (!scene) return;
    const { frame } = scene, world = ({ x, y }: XY) => new THREE.Vector3(x, y, 0).applyMatrix4(frame);
    for (const [tone, line] of this.strokes) {
      const points = scene.strokes.flatMap((stroke) => (stroke.tone === tone ? stroke.path.slice(1).flatMap((to, i) => [...world(stroke.path[i]).toArray(), ...world(to).toArray()]) : []));
      line.visible = points.length > 0;
      if (!points.length) continue;
      line.geometry.dispose();
      line.geometry = new LineSegmentsGeometry().setPositions(points);
      if (TONES[tone].dash) line.computeLineDistances();
    }
    this.paper.visible = scene.paper > 0;
    this.paper.matrix.copy(frame).scale(new THREE.Vector3(scene.paper || 1, scene.paper || 1, 1));
    this.paper.matrixWorldNeedsUpdate = true;
    this.lay(scene.picture, frame);
    this.fresh(this.dots, scene.dots.flatMap(({ at }) => world(at).toArray()), scene.dots.flatMap(({ tone }) => this.tints[tone].toArray()));
    const faces: number[] = [];
    for (const { outer, holes, on } of scene.fills) {
      if (!on) continue;
      const flat = (path: XY[], turn: boolean) => { const list = path.map(({ x, y }) => new THREE.Vector2(x, y)); return THREE.ShapeUtils.isClockWise(list) === turn ? list : list.reverse(); };
      const edge = flat(outer, false), inner = holes.map((hole) => flat(hole, true)), all = [edge, ...inner].flat();
      for (const corners of THREE.ShapeUtils.triangulateShape(edge, inner)) for (const i of corners) faces.push(...world(all[i]).toArray());
    }
    this.fresh(this.fill, faces);
    this.rings.visible = scene.marks.length > 0;
    for (const sign of signs) {
      let button = this.signs.get(sign.id);
      if (!button) { button = document.createElement("button"); button.type = "button"; this.stage.labels.appendChild(button); this.signs.set(sign.id, button); }
      button.className = `sign${sign.on ? " on" : ""}`;
      button.textContent = sign.text;
      button.title = `${sign.name}. Click it and press Delete to take it away.`;
      button.setAttribute("aria-label", sign.name);
      button.setAttribute("aria-pressed", String(sign.on));
      button.onclick = sign.press;
    }
    if (scene.word) this.word.textContent = scene.word.text;
  }

  private lay(picture: SheetPicture | null, frame: THREE.Matrix4) {
    const material = this.under.material as THREE.MeshBasicMaterial;
    this.under.visible = Boolean(picture);
    if (material.map && material.map.image !== picture?.image) { material.map.dispose(); material.map = null; }
    if (!picture) return;
    if (!material.map) { material.map = new THREE.Texture(picture.image); material.map.colorSpace = THREE.SRGBColorSpace; material.map.needsUpdate = true; material.needsUpdate = true; }
    this.under.matrix.copy(frame).multiply(new THREE.Matrix4().makeTranslation(picture.x, picture.y, 0)).scale(new THREE.Vector3(picture.width, picture.height, 1));
    this.under.matrixWorldNeedsUpdate = true;
  }

  private fresh(target: THREE.Points | THREE.Mesh | THREE.LineSegments, points: number[], colors?: number[]) {
    target.visible = points.length > 0;
    target.geometry.dispose();
    target.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    if (colors) target.geometry.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
  }

  /** What has a size on the screen and not on the sheet: dashes, rings, signs and the word. */
  private place() {
    const { scene, stage } = this;
    if (!scene) return;
    const { frame } = scene, world = ({ x, y }: XY) => new THREE.Vector3(x, y, 0).applyMatrix4(frame), pixel = stage.pixelSize(world({ x: 0, y: 0 }));
    for (const tone of NAMES) if (TONES[tone].dash) this.strokes.get(tone)!.material.dashScale = 1 / pixel;
    if (scene.marks.length) this.fresh(this.rings, scene.marks.flatMap((at) => [RING, RING + 1].flatMap((size) => Array.from({ length: 24 }, (_, i) => [i, i + 1].map((k) => (k * Math.PI) / 12)).flatMap((pair) => pair.flatMap((angle) => world({ x: at.x + size * pixel * Math.cos(angle), y: at.y + size * pixel * Math.sin(angle) }).toArray())))));
    const taken: Array<{ x: number; y: number }> = [];
    for (const sign of scene.signs) {
      const button = this.signs.get(sign.id)!, at = stage.project(world(sign.at)), to = stage.project(world({ x: sign.at.x + sign.beside.x * pixel, y: sign.at.y + sign.beside.y * pixel })), far = Math.hypot(to.x - at.x, to.y - at.y) || 1;
      const spot = { x: at.x + ((to.x - at.x) / far) * 13, y: at.y + ((to.y - at.y) / far) * 13 };
      let tries = 0;
      while (tries < 4 && taken.some((other) => Math.abs(other.x - spot.x) < 17 && Math.abs(other.y - spot.y) < 17)) { spot.x += 18; tries += 1; }
      button.hidden = at.behind || tries === 4 || spot.x < 0 || spot.y < 0 || spot.x > stage.host.clientWidth || spot.y > stage.host.clientHeight;
      if (!button.hidden) taken.push(spot);
      button.style.transform = `translate(${Math.round(spot.x)}px, ${Math.round(spot.y)}px) translate(-50%, -50%)`;
    }
    if (scene.word) { const at = stage.project(world(scene.word.at)); this.word.style.transform = `translate(${Math.round(at.x)}px, ${Math.round(at.y)}px) translate(-50%, -30px)`; }
  }
}
