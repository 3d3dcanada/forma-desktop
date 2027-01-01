// The ruler on screen: three arms from the corner it stands at, with a line for every millimetre and longer ones at 5 and 10.

import * as THREE from "three";
import type { Stage } from "./Stage";

const LONG = 100; // mm

export class RulerMark {
  private lines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ depthTest: false, transparent: true, opacity: 0.9, color: "#ffb02e" }));

  constructor(private stage: Stage) {
    const points: number[] = [], arm = (put: (along: number, off: number) => [number, number, number]) => {
      points.push(...put(0, 0), ...put(LONG, 0));
      for (let at = 1; at <= LONG; at += 1) points.push(...put(at, 0), ...put(at, at % 10 ? (at % 5 ? 1 : 2) : 3.5));
    };
    arm((along, off) => [along, -off, 0]);
    arm((along, off) => [-off, along, 0]);
    arm((along, off) => [-off * Math.SQRT1_2, -off * Math.SQRT1_2, along]);
    this.lines.geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    this.lines.matrixAutoUpdate = false;
    this.lines.renderOrder = 7;
    this.lines.visible = false;
    stage.helpers.add(this.lines);
  }

  set(frame: THREE.Matrix4 | null) {
    this.lines.visible = frame !== null;
    if (frame) this.lines.matrix.copy(frame);
    this.lines.matrixWorldNeedsUpdate = true;
    this.stage.invalidate();
  }

  dispose() { this.stage.helpers.remove(this.lines); this.lines.geometry.dispose(); }
}
