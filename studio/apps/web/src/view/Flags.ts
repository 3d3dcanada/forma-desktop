// Numbers on the part where a check found something. Each is a button.

import * as THREE from "three";
import type { Stage } from "./Stage";

type Flag = { key: string; number: number; text: string; at: THREE.Vector3; out: THREE.Vector3; on: boolean; press: () => void };

const APART = 16; // CSS pixels. Closer than that, only the first of two shows; both are in the list beside it.

export class Flags {
  private flags: Flag[] = [];
  private buttons = new Map<string, HTMLButtonElement>();
  private stop: () => void;

  constructor(private stage: Stage) {
    this.stop = stage.onFrame(() => this.place());
  }

  dispose() {
    this.stop();
    this.set([]);
  }

  set(flags: Flag[]) {
    if (!flags.length && !this.flags.length) return;
    this.flags = flags;
    for (const [key, button] of this.buttons) if (!flags.some((flag) => flag.key === key)) { button.remove(); this.buttons.delete(key); }
    for (const flag of flags) {
      let button = this.buttons.get(flag.key);
      if (!button) {
        button = document.createElement("button");
        button.type = "button";
        this.stage.labels.appendChild(button);
        this.buttons.set(flag.key, button);
      }
      button.textContent = String(flag.number);
      button.title = flag.text;
      button.setAttribute("aria-label", `Problem ${flag.number}: ${flag.text}`);
      button.onclick = flag.press;
    }
    this.stage.invalidate();
  }

  private place() {
    if (!this.flags.length) return;
    const width = this.stage.host.clientWidth, height = this.stage.host.clientHeight, taken: Array<{ x: number; y: number }> = [], eye = this.stage.camera.position;
    for (const flag of [...this.flags].sort((a, b) => Number(b.on) - Number(a.on))) {
      const button = this.buttons.get(flag.key), at = this.stage.project(flag.at);
      if (!button) continue;
      button.hidden = at.behind || at.x < 0 || at.y < 0 || at.x > width || at.y > height || taken.some((other) => Math.hypot(other.x - at.x, other.y - at.y) < APART);
      if (button.hidden) continue;
      taken.push(at);
      button.className = `flag${flag.on ? " on" : ""}${flag.out.dot(eye.clone().sub(flag.at)) < 0 ? " far" : ""}`;
      button.style.transform = `translate(${Math.round(at.x)}px, ${Math.round(at.y)}px) translate(-50%, -50%)`;
    }
  }
}
