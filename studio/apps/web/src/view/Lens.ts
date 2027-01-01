// A round glass beside the finger: what lies under it, twice as large, with the sizes of what is being drawn.

import type { Stage } from "./Stage";

const SIZE = 124, TIMES = 2, OFF = 112, TOP = 72; // CSS pixels: across, how much larger, from the finger, the keys on top

export class Lens {
  private box = document.createElement("div");
  private glass = document.createElement("canvas");
  private words = document.createElement("span");
  private at: { x: number; y: number } | null = null;
  private stop: () => void;

  constructor(private stage: Stage) {
    this.box.className = "lens";
    this.box.hidden = true;
    this.box.append(this.glass, this.words);
    stage.labels.appendChild(this.box);
    this.stop = stage.onDrawn(() => this.draw());
  }

  dispose() {
    this.stop();
    this.box.remove();
  }

  set(at: { x: number; y: number; text: string } | null) {
    this.at = at;
    this.box.hidden = !at;
    if (!at) return;
    this.words.textContent = at.text;
    this.words.hidden = !at.text;
    const wide = this.stage.host.clientWidth, half = SIZE / 2 + 6, above = at.y - OFF - half > TOP;
    // Above the finger, and near the top beside it.
    const x = above ? Math.min(Math.max(at.x, half), wide - half) : at.x > wide / 2 ? at.x - OFF : at.x + OFF, y = above ? at.y - OFF : Math.max(TOP + half, at.y);
    this.box.style.transform = `translate(${Math.round(x - SIZE / 2)}px, ${Math.round(y - SIZE / 2)}px)`;
    this.stage.invalidate();
  }

  private draw() {
    const { at, glass, stage } = this;
    if (!at) return;
    const ratio = stage.renderer.getPixelRatio(), across = Math.round(SIZE * ratio), seen = across / TIMES, pen = glass.getContext("2d");
    if (!pen) return;
    if (glass.width !== across) glass.width = glass.height = across;
    pen.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--stage");
    pen.fillRect(0, 0, across, across);
    pen.drawImage(stage.renderer.domElement, at.x * ratio - seen / 2, at.y * ratio - seen / 2, seen, seen, 0, 0, across, across);
    pen.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--text");
    pen.lineWidth = ratio;
    pen.globalAlpha = 0.7;
    pen.beginPath();
    for (const [x, y] of [[1, 0], [0, 1]]) for (const way of [-1, 1]) { pen.moveTo(across / 2 + x * way * 6 * ratio, across / 2 + y * way * 6 * ratio); pen.lineTo(across / 2 + x * way * 16 * ratio, across / 2 + y * way * 16 * ratio); }
    pen.stroke();
    pen.globalAlpha = 1;
  }
}
