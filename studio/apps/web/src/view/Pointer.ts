// What the mouse does on the canvas. Turning and moving the view belong to OrbitControls; this decides when a press
// is meant for a body instead, tells clicks from drags, and lights up what a click would pick.

import { TOUCH, Vector3 } from "three";
import type { Pick } from "@/ui/studio";
import type { BodyView } from "./BodyView";
import { cornerOf } from "./corner";
import { Marks } from "./Marks";
import { pick, type Hit } from "./picking";
import type { Stage } from "./Stage";

export type PointerMode = {
  /** What a click here would pick, or null. Edges are only looked for when `edges` is true. */
  want: (hit: Hit) => Pick | null;
  edges: boolean;
  /** Corners too: how many CSS pixels around one mean the corner. */
  corners?: number;
  /** True for a pick that is not lit up under the pointer, because something is being shown there. */
  plain?: (picked: Pick) => boolean;
  click: (picked: Pick | null, event: PointerEvent, hit: Hit | null) => void;
  /** What the pointer looks like where nothing can be picked. */
  cursor?: string;
  /** Takes the press for itself. Gives true when it did. */
  press?: (event: PointerEvent, hit: Hit | null) => boolean;
  /** A press on the part that goes on as a drag. Gives true when the tool's handle is to follow the hand from there. */
  pulls?: (hit: Hit, event: PointerEvent) => boolean;
  /** A click with the right button. Pulling with it moves the view. */
  menu?: (hit: Hit | null, event: PointerEvent) => void;
  /** A finger held still for half a second. */
  hold?: (hit: Hit | null, event: PointerEvent) => void;
  /** One finger on nothing moves the view instead of turning it. */
  pan?: boolean;
  /** A second finger came down: what the first one had begun is not meant. */
  cancel?: () => void;
  /** Called for every move without a button, also over nothing. */
  move?: (hit: Hit | null, event: PointerEvent) => void;
};

const CLICK = 5; // CSS pixels the pointer may wander during a click
const HOLD = 500; // ms

export class Pointer {
  mode: PointerMode | null = null;
  /** True when a handle has the pointer. */
  handled: (event: PointerEvent) => boolean = () => false;
  /** True while a handle still holds on after the button is up: it waits for a typed number. */
  taken: () => boolean = () => false;
  private waiting: PointerEvent | null = null;
  private down: { x: number; y: number; hit: Hit | null } | null = null;
  private holding = 0;
  private right: { x: number; y: number } | null = null;
  private lit: BodyView | null = null;
  private stop: Array<() => void> = [];
  /** On the corner that a click would take. */
  private dot: Marks;

  constructor(private stage: Stage, private views: () => Iterable<BodyView>) {
    const { host } = stage, canvas = stage.renderer.domElement;
    this.dot = new Marks(stage);
    const on = <K extends keyof HTMLElementEventMap>(target: HTMLElement | Window, type: K, run: (event: HTMLElementEventMap[K]) => void, capture = false) => {
      target.addEventListener(type, run as EventListener, capture);
      this.stop.push(() => target.removeEventListener(type, run as EventListener, capture));
    };
    // Capture on the host runs before OrbitControls sees the press on the canvas.
    on(host, "pointerdown", (event) => {
      if (event.target !== canvas) return;
      if (event.isPrimary) this.stage.controls.enabled = true; // a second finger does not take the view while a handle is held
      (document.activeElement as HTMLElement | null)?.blur?.();
      this.right = event.button === 2 ? { x: event.clientX, y: event.clientY } : null;
      window.clearTimeout(this.holding);
      if (!event.isPrimary) { this.down = null; this.mode?.cancel?.(); return; } // a second finger: this is no tap
      if (event.button !== 0) return;
      this.stage.controls.touches.ONE = this.mode?.pan ? TOUCH.PAN : TOUCH.ROTATE;
      const hit = this.find(event), handled = this.handled(event);
      // A press on a handle that never moves was meant for the part behind it.
      // Under a finger the handle is large and stands beside it, so it is that which was meant.
      if (handled) this.down = event.pointerType === "touch" ? null : hit && { x: event.clientX, y: event.clientY, hit };
      if (handled) return;
      if (this.mode?.press?.(event, hit)) {
        // A finger is still counted, so that a second one can go on to zoom; it turns nothing by itself.
        if (event.pointerType === "touch") this.stage.controls.touches.ONE = null; else this.stage.controls.enabled = false;
        return;
      }
      this.down = { x: event.clientX, y: event.clientY, hit };
      if (event.pointerType === "touch" && this.mode?.hold) this.holding = window.setTimeout(() => {
        if (!this.down) return;
        this.down = null;
        this.stage.controls.enabled = false; // the finger still lies there, and turns nothing now
        this.mode?.hold?.(hit, event);
      }, HOLD);
    }, true);
    on(window, "pointermove", (event) => { if (this.down && event.isPrimary && Math.hypot(event.clientX - this.down.x, event.clientY - this.down.y) > CLICK * 2) window.clearTimeout(this.holding); });
    on(window, "pointercancel", () => { window.clearTimeout(this.holding); this.down = null; this.stage.controls.enabled = true; });
    on(window, "pointerup", (event) => {
      window.clearTimeout(this.holding);
      const { down, right } = this;
      this.down = this.right = null;
      this.stage.controls.enabled = true; // a press on a body had switched it off
      if (right && event.button === 2 && Math.hypot(event.clientX - right.x, event.clientY - right.y) <= CLICK && !this.taken()) return this.mode?.menu?.(this.find(event), event);
      if (!down || Math.hypot(event.clientX - down.x, event.clientY - down.y) > (event.pointerType === "touch" ? CLICK * 2 : CLICK) || !this.mode || this.taken()) return;
      this.mode.click(down.hit && this.mode.want(down.hit), event, down.hit);
    });
    on(canvas, "pointermove", (event) => {
      if (event.buttons) return;
      if (!this.waiting) requestAnimationFrame(() => this.hover());
      this.waiting = event;
    });
    on(canvas, "pointerleave", () => { this.waiting = null; this.light(null); });
    on(canvas, "contextmenu", (event) => event.preventDefault());
  }

  dispose() {
    window.clearTimeout(this.holding);
    this.stop.forEach((run) => run());
    this.dot.dispose();
  }

  /** A press that turned into a drag of a body is no click. */
  forget() {
    this.down = null;
  }

  private find(event: PointerEvent) {
    return this.mode ? pick(this.stage, this.views(), event.clientX, event.clientY, this.mode) : null;
  }

  private hover() {
    const event = this.waiting;
    this.waiting = null;
    if (!event || !this.mode) return;
    const busy = this.handled(event), hit = busy ? null : this.find(event);
    this.mode.move?.(hit, event);
    const wanted = hit && this.mode.want(hit);
    this.light(wanted && !this.mode.plain?.(wanted) ? { view: hit.view, picked: wanted } : null);
    this.stage.renderer.domElement.style.cursor = busy ? "grab" : wanted ? "pointer" : this.mode.cursor ?? "";
  }

  private light(what: { view: BodyView; picked: Pick } | null) {
    if (this.lit && this.lit !== what?.view) this.lit.light("hover", [], []);
    this.lit = what?.view ?? null;
    const corner = what?.picked.kind === "point" ? cornerOf(what.view, what.picked.id) : null;
    this.dot.set(corner ? [{ at: new Vector3(...corner).applyMatrix4(what!.view.group.matrix), way: null, radius: 6, on: true }] : []);
    if (what) {
      const { picked, view } = what;
      view.light("hover", picked.kind === "face" ? [picked.id] : picked.kind === "body" ? view.data.faces.map((face) => face.id) : [], picked.kind === "edge" ? [picked.id] : []);
    }
    this.stage.invalidate();
  }
}
