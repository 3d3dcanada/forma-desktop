// What somebody wrote or drew on a side of a part. A line lies on the part itself, so it moves, hides and is in a picture
// with it. Words are labels, and are painted into a picture after it was taken.

import * as THREE from "three";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import type { Note } from "@/doc/types";
import type { BodyView } from "./BodyView";
import type { Stage } from "./Stage";

export type NoteMark = { key: string; view: BodyView; note: Note; on?: boolean; /** Missing while it can only be read. */ press?: () => void };
const INK = "#ffb02e", WIDE = 2.5; // CSS pixels
const ink = (width: number) => new LineMaterial({ color: INK, linewidth: width, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });

export class Notes {
  private marks: NoteMark[] = [];
  private lines = new Map<string, { line: LineSegments2; view: BodyView; points: Note["points"] }>();
  private labels = new Map<string, HTMLButtonElement>();
  private look = ink(WIDE);
  private stop: () => void;

  constructor(private stage: Stage) {
    this.stop = stage.onFrame(() => this.place());
    stage.overPicture = (paper, camera) => this.paint(paper, camera);
  }

  dispose() {
    this.stop();
    this.set([]);
    this.look.dispose();
    this.stage.overPicture = null;
  }

  set(marks: NoteMark[]) {
    if (!marks.length && !this.marks.length) return;
    this.marks = marks;
    const drawn = new Map(marks.filter(({ note }) => note.points.length > 1).map((mark) => [mark.key, mark]));
    for (const [key, { line, view, points }] of this.lines) {
      const now = drawn.get(key);
      if (now && now.view === view && now.note.points === points) { drawn.delete(key); continue; }
      line.removeFromParent();
      line.geometry.dispose();
      this.lines.delete(key);
    }
    for (const [key, { view, note: { points } }] of drawn) {
      const line = new LineSegments2(new LineSegmentsGeometry().setPositions(points.slice(1).flatMap((point, i) => [...points[i], ...point])), this.look);
      line.raycast = () => {};
      line.renderOrder = 3;
      view.group.add(line);
      this.lines.set(key, { line, view, points });
    }
    for (const [key, label] of this.labels) if (!marks.some((mark) => mark.key === key)) { label.remove(); this.labels.delete(key); }
    for (const { key, view, note, on, press } of marks) {
      let label = this.labels.get(key);
      if (!label) {
        label = document.createElement("button");
        label.type = "button";
        this.stage.labels.appendChild(label);
        this.labels.set(key, label);
      }
      label.textContent = note.text ?? "";
      label.className = `note${note.text ? "" : " bare"}${on ? " on" : ""}`;
      label.title = note.text ?? "A line that was drawn";
      label.setAttribute("aria-label", `Note on ${view.body.name}: ${note.text ?? "a line"}`);
      label.disabled = !press;
      label.onclick = press ?? null;
    }
    this.stage.invalidate();
  }

  /** Where it is, or null when its side looks away. */
  private spot({ view, note }: NoteMark, eye: THREE.Vector3) {
    const at = new THREE.Vector3(...note.points[0]).applyMatrix4(view.group.matrix);
    return view.group.visible && new THREE.Vector3(...note.out).transformDirection(view.group.matrix).dot(eye.clone().sub(at)) > 0 ? at : null;
  }

  private place() {
    const { clientWidth, clientHeight } = this.stage.host;
    for (const mark of this.marks) {
      const label = this.labels.get(mark.key), at = this.spot(mark, this.stage.camera.position), seen = at && this.stage.project(at);
      if (!label) continue;
      label.hidden = !seen || seen.behind || seen.x < 0 || seen.y < 0 || seen.x > clientWidth || seen.y > clientHeight;
      if (seen && !label.hidden) label.style.transform = `translate(${Math.round(seen.x)}px, ${Math.round(seen.y)}px) translate(-50%, ${mark.note.text ? "calc(-100% - 9px)" : "-50%"})`;
    }
  }

  private paint(paper: CanvasRenderingContext2D, camera: THREE.Camera) {
    const { width, height } = paper.canvas, size = Math.max(11, Math.round(width / 40));
    paper.font = `500 ${size}px Geist, sans-serif`;
    paper.textBaseline = "middle";
    for (const mark of this.marks) {
      const at = mark.note.text ? this.spot(mark, camera.position) : null;
      if (!at || !mark.note.text) continue;
      const seen = at.project(camera), x = ((seen.x + 1) / 2) * width, y = ((1 - seen.y) / 2) * height;
      let words = mark.note.text;
      while (words.length > 1 && paper.measureText(words).width > width * 0.6) words = `${words.replace(/…$/, "").slice(0, -1)}…`;
      const wide = paper.measureText(words).width + size, high = size * 1.7, left = Math.min(width - wide - 2, Math.max(2, x - wide / 2)), top = Math.max(2, y - high - size * 0.6);
      paper.fillStyle = "#17191b";
      paper.beginPath();
      paper.roundRect(left, top, wide, high, size * 0.35);
      paper.fill();
      paper.fillStyle = INK;
      paper.beginPath();
      paper.arc(x, y, size * 0.22, 0, 2 * Math.PI);
      paper.fill();
      paper.fillStyle = "#ffffff";
      paper.fillText(words, left + size / 2, top + high / 2);
    }
  }
}
