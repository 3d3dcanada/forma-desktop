// What this computer remembers: look, units and grid. Nothing about a project is kept here.

import { Store } from "./store";

export type Prefs = { theme: "dark" | "light"; units: "mm" | "in"; snap: boolean; grid: number; /** What a click takes: the whole body first, or at once a side, an edge or a corner of it. */ takes: "whole" | "side" | "edge" | "corner"; /** And a tap, on a phone. */ tap: "whole" | "side" | "edge" | "corner"; follow: boolean; material: string; drawnBy: string; toured: boolean; /** Minutes in which something was made, up to the one offer of headStart.ts. */ built: number; /** The wheel was opened once, so the hint about it is not needed. */ touched: boolean; printer: string; printerSize: [number, number, number]; clearance: number | null; slicer: string; model: string };
const KEY = "gary.prefs";
const DEFAULTS: Prefs = { theme: "dark", units: "mm", snap: true, grid: 1, takes: "whole", tap: "side", follow: true, material: "PLA", drawnBy: "", toured: false, built: 0, touched: false, printer: "", printerSize: [220, 220, 250], clearance: null, slicer: "", model: "" };

function load(): Prefs {
  try {
    return { ...DEFAULTS, ...(JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Prefs>) };
  } catch {
    return DEFAULTS;
  }
}

export const prefs = new Store<Prefs>(typeof window === "undefined" ? DEFAULTS : load());

prefs.subscribe(() => {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs.get()));
  } catch {
    // Private windows may refuse storage. The choice still holds until the window closes.
  }
});
