// The five steps of the first run: which are done, and what the next one asks for.

import { prefs } from "./prefs";
import { Store } from "./store";

export type Step = { id: string; title: string; first: string; small?: string; turn?: string; then?: string };
export const STEPS: Step[] = [
  { id: "add", title: "Add a shape", first: "Pull a box from the shapes onto the workplane.", small: "Press Add and choose Box." },
  { id: "pushpull", title: "Pull it taller", first: "Click the box, then its top, and press Pull.", small: "Touch the top of the box.", turn: "Pull the arrow up, or turn the dial and press Done.", then: "Click the top of the box, pull the arrow up and press OK." },
  { id: "hole", title: "Cut a hole", first: "Press Hole above the shapes, pull a cylinder into the box and press Cut It Out.", small: "Touch a flat face where the hole goes, then Hole.", turn: "Touch the face where the hole goes, set its size and press Done.", then: "Click a flat face where the hole goes and press OK." },
  { id: "fillet", title: "Round an edge", first: "Click an edge and press Round.", small: "Press Side, choose Edge and touch an edge.", turn: "Pull the ring, or turn the dial and press Done.", then: "Click an edge, pull the arrow and press OK." },
  { id: "export", title: "Save it for printing", first: "Press Export.", small: "Press Print It.", then: "Press Save next to 3MF. That file goes into your slicer." },
];

type State = { on: boolean; done: ReadonlySet<string> };
const guide = new Store<State>({ on: false, done: new Set() });

export const guideStore = guide;
/** It is offered once: starting it counts as seen. */
export function startGuide() {
  prefs.set({ toured: true });
  guide.set({ on: true, done: new Set() });
}
export function endGuide() {
  prefs.set({ toured: true });
  guide.set({ on: false });
}
/** Something was done, in whatever order the person likes. */
export function did(id: string) {
  const { on, done } = guide.get();
  if (on && !done.has(id)) guide.set({ done: new Set(done).add(id) });
}
