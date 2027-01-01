// Rings on the part: where holes will go, drawn at once while the real shape is still being worked out, and picked corners.

import * as THREE from "three";
import type { Stage } from "./Stage";

/** `radius` is in mm, or in CSS pixels for a mark that faces the viewer and stays as large. A `frame` is drawn in place of the ring: half its width and half its height. */
export type Mark = { at: THREE.Vector3; way: THREE.Vector3 | null; radius: number; on: boolean; frame?: [THREE.Vector3, THREE.Vector3] };
const SIDES = 48, CROSS = 5; // CSS pixels

export class Marks {
  private lines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ depthTest: false, transparent: true, color: "#ffb02e" }));
  private marks: Mark[] = [];
  private stop: () => void;

  constructor(private stage: Stage) {
    this.lines.renderOrder = 9;
    this.lines.frustumCulled = false;
    this.lines.visible = false;
    stage.helpers.add(this.lines);
    this.stop = stage.onFrame(() => this.place());
  }

  dispose() {
    this.stop();
    this.stage.helpers.remove(this.lines);
    this.lines.geometry.dispose();
  }

  set(marks: Mark[]) {
    this.marks = marks;
    this.lines.visible = marks.length > 0;
    this.stage.invalidate();
  }

  private place() {
    if (!this.marks.length) return;
    const points: number[] = [];
    for (const { at, way: along, radius: size, on, frame } of this.marks) {
      if (frame) {
        const [a, b] = frame, corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => at.clone().addScaledVector(a, x).addScaledVector(b, y));
        corners.forEach((corner, i) => points.push(...corner.toArray(), ...corners[(i + 1) % 4].toArray()));
        continue;
      }
      const way = along ?? this.stage.camera.getWorldDirection(new THREE.Vector3()), radius = along ? size : size * this.stage.pixelSize(at);
      const u = new THREE.Vector3(Math.abs(way.x) < 0.9 ? 1 : 0, Math.abs(way.x) < 0.9 ? 0 : 1, 0), v = new THREE.Vector3(), pixel = this.stage.pixelSize(at);
      u.addScaledVector(way, -u.dot(way)).normalize();
      v.crossVectors(way, u);
      const spot = (a: number, b: number) => points.push(at.x + u.x * a + v.x * b, at.y + u.y * a + v.y * b, at.z + u.z * a + v.z * b);
      for (const wide of on ? [radius, radius + pixel, radius + 2 * pixel] : [radius]) for (let i = 0; i < SIDES; i += 1) for (const k of [i, i + 1]) spot(wide * Math.cos((k * 2 * Math.PI) / SIDES), wide * Math.sin((k * 2 * Math.PI) / SIDES));
      const c = CROSS * pixel;
      if (along) { spot(-c, 0); spot(c, 0); spot(0, -c); spot(0, c); }
    }
    const old = this.lines.geometry.getAttribute("position") as THREE.BufferAttribute | undefined;
    if (old?.array.length === points.length) { (old.array as Float32Array).set(points); old.needsUpdate = true; }
    else { this.lines.geometry.dispose(); this.lines.geometry = new THREE.BufferGeometry(); this.lines.geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3)); }
  }
}
