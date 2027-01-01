// Sizes drawn on the part: a thin line with ends, and a label that turns into a text box when it is clicked.

import * as THREE from "three";
import { corners, type Stage } from "./Stage";

export type Dim = {
  id: string;
  from: THREE.Vector3; // both ends on the part, in world space
  to: THREE.Vector3;
  away: THREE.Vector3; // the direction in which the line is held off the part
  gap?: number; // CSS pixels between the part and the line
  beyond?: boolean; // the label stands past `from`, off what is measured, and not on the middle of the line
  text: string;
  name: string; // for a screen reader: "Width"
  quiet?: boolean; // measured, not set
  mark?: boolean; // from the ruler, and not a size of the part
  /** Missing for a size that can only be read. Gives false when the text is not a size. */
  set?: (typed: string) => boolean;
};

const BEYOND = 34; // CSS pixels

export class Dims {
  private lines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ depthTest: false, transparent: true, opacity: 0.85 }));
  private dims: Dim[] = [];
  private labels = new Map<string, HTMLElement>();
  private stop: () => void;
  /** Where the labels stand, for what must not cover them. */
  spots: Array<{ x: number; y: number; wide: number; high: number }> = [];
  /** Labels are moved out of this circle: the handles are there. */
  keepClear: () => { at: { x: number; y: number }; reach: number } | null = () => null;

  constructor(private stage: Stage) {
    this.lines.renderOrder = 8;
    this.lines.frustumCulled = false;
    stage.helpers.add(this.lines);
    this.stop = stage.onFrame(() => this.place());
  }

  set color(color: string) {
    this.lines.material.color.set(color);
  }

  dispose() {
    this.stop();
    this.set([]);
    this.stage.helpers.remove(this.lines);
  }

  set(dims: Dim[]) {
    this.dims = dims;
    for (const [id, label] of this.labels) if (!dims.some((dim) => dim.id === id)) { this.labels.delete(id); const box = label.querySelector("input"); if (box && box === document.activeElement) box.blur(); else label.remove(); } // leaving the box takes it away
    for (const dim of dims) {
      let label = this.labels.get(dim.id);
      if (label && (label.tagName === "BUTTON") !== Boolean(dim.set) && !label.querySelector("input")) { label.remove(); label = undefined; }
      if (!label) {
        label = document.createElement(dim.set ? "button" : "div");
        label.className = "dim";
        this.stage.labels.appendChild(label);
        this.labels.set(dim.id, label);
      }
      if (label.dataset.editing) continue;
      label.textContent = dim.text;
      label.className = dim.mark ? "dim mark" : dim.quiet ? "dim quiet" : "dim";
      label.setAttribute("aria-label", `${dim.name} ${dim.text}${dim.set ? ", change" : ""}`);
      label.title = dim.set ? `${dim.name}. Click to change it.` : dim.name;
      label.onclick = dim.set ? () => this.edit(dim.id) : null;
      label.onkeydown = dim.set ? (event) => { if (event.key === "Enter" && !label.dataset.editing) { event.preventDefault(); this.edit(dim.id); } } : null;
    }
    this.lines.visible = dims.length > 0;
    this.stage.invalidate();
  }

  edit(id: string) {
    const dim = this.dims.find((item) => item.id === id), label = this.labels.get(id);
    if (!dim?.set || !label || label.dataset.editing) return;
    const box = document.createElement("input");
    box.value = dim.text.replace(/^[ØR] |\s*(mm|in|°)$/g, "");
    box.setAttribute("aria-label", dim.name);
    box.inputMode = "decimal";
    box.enterKeyHint = "done";
    // Inside a button a space would press it, so the box takes the button's place.
    const holder = document.createElement("div");
    holder.className = "dim editing";
    holder.dataset.editing = "1";
    holder.style.transform = label.style.transform;
    holder.appendChild(box);
    label.replaceWith(holder);
    this.labels.set(id, holder);
    let over = false;
    const leave = () => { if (over) return; over = true; holder.remove(); this.labels.delete(id); this.set(this.dims); };
    box.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Escape") leave();
      if (event.key !== "Enter") return;
      const now = this.dims.find((item) => item.id === id) ?? dim;
      if (now.set?.(box.value)) leave();
      else holder.classList.add("wrong");
    });
    box.addEventListener("blur", leave);
    box.focus();
    box.select();
  }

  private place() {
    const put: typeof this.spots = (this.spots = []);
    if (!this.dims.length) return;
    /** A label that would lie on one that is there already goes up past it: on a small screen two sizes meet. */
    const show = (label: HTMLElement, x: number, y: number) => {
      const wide = label.offsetWidth + 4, high = label.offsetHeight + 4;
      if (!label.hidden) {
        for (let k = 0; k < put.length; k++) {
          const other = put.find((one) => Math.abs(one.x - x) < (one.wide + wide) / 2 && Math.abs(one.y - y) < (one.high + high) / 2);
          if (!other) break;
          y = other.y - (other.high + high) / 2;
        }
        put.push({ x, y, wide, high });
      }
      label.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px) translate(-50%, -50%)`;
    };
    const points: number[] = [], clear = this.keepClear(), width = this.stage.host.clientWidth, height = this.stage.host.clientHeight;
    for (const dim of this.dims) {
      const label = this.labels.get(dim.id);
      if (!label) continue;
      const middle = dim.from.clone().add(dim.to).multiplyScalar(0.5);
      const pixel = this.stage.pixelSize(middle);
      if (dim.beyond) {
        const a = this.stage.project(dim.from), b = this.stage.project(dim.to), far = Math.hypot(a.x - b.x, a.y - b.y) || 1, x = a.x + ((a.x - b.x) / far) * BEYOND, y = a.y + ((a.y - b.y) / far) * BEYOND * 0.7;
        const side = dim.away.clone().multiplyScalar(5 * pixel);
        points.push(...dim.from.toArray(), ...dim.to.toArray(), ...dim.from.clone().add(side).toArray(), ...dim.from.clone().sub(side).toArray());
        label.hidden = a.behind || x < 0 || y < 0 || x > width || y > height;
        show(label, x, y);
        continue;
      }
      let gap = dim.gap ?? 26;
      let at = this.stage.project(middle.clone().addScaledVector(dim.away, gap * pixel));
      for (let i = 0; clear && i < 12 && Math.hypot(at.x - clear.at.x, at.y - clear.at.y) < clear.reach; i += 1) {
        gap += 14;
        at = this.stage.project(middle.clone().addScaledVector(dim.away, gap * pixel));
      }
      const a = dim.from.clone().addScaledVector(dim.away, gap * pixel), b = dim.to.clone().addScaledVector(dim.away, gap * pixel);
      const tick = dim.away.clone().multiplyScalar(5 * pixel);
      points.push(...a.toArray(), ...b.toArray(), ...dim.from.clone().addScaledVector(dim.away, 4 * pixel).toArray(), ...a.clone().add(tick).toArray(), ...dim.to.clone().addScaledVector(dim.away, 4 * pixel).toArray(), ...b.clone().add(tick).toArray());
      label.hidden = at.behind || at.x < 0 || at.y < 0 || at.x > width || at.y > height;
      show(label, at.x, at.y);
    }
    const old = this.lines.geometry.getAttribute("position") as THREE.BufferAttribute | undefined;
    if (old?.array.length === points.length) { (old.array as Float32Array).set(points); old.needsUpdate = true; }
    else { this.lines.geometry.dispose(); this.lines.geometry = new THREE.BufferGeometry(); this.lines.geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3)); }
  }
}

/**
 * Where to draw width, depth and height of a box so that they face the camera: along the two bottom edges nearest
 * to it, and up the corner at the side of the view.
 */
export function boxDims(box: THREE.Box3, matrix: THREE.Matrix4, camera: THREE.Vector3) {
  const local = camera.clone().applyMatrix4(matrix.clone().invert()), centre = box.getCenter(new THREE.Vector3());
  const sx = local.x >= centre.x ? 1 : -1, sy = local.y >= centre.y ? 1 : -1;
  const x = sx > 0 ? box.max.x : box.min.x, y = sy > 0 ? box.max.y : box.min.y, x0 = sx > 0 ? box.min.x : box.max.x;
  const z = box.min.z, at = (px: number, py: number, pz: number) => new THREE.Vector3(px, py, pz).applyMatrix4(matrix);
  const way = (dx: number, dy: number, dz: number) => new THREE.Vector3(dx, dy, dz).transformDirection(matrix);
  // The far end of the near edge is at the side of the picture. Height goes there, clear of the other two.
  return {
    width: { from: at(box.min.x, y, z), to: at(box.max.x, y, z), away: way(0, sy, 0) },
    depth: { from: at(x, box.min.y, z), to: at(x, box.max.y, z), away: way(sx, 0, 0) },
    height: { from: at(x0, y, box.min.z), to: at(x0, y, box.max.z), away: way(-sx, 0, 0) },
  };
}

export { corners };
