// What was copied: a note of which bodies, at which version, of which project. The service makes the copies when they
// are pasted, so a big part costs no more than a small one. Every window of GaryCAD reads the same note.

import type { Transform, Vec3 } from "@/doc/types";

export type Copied = { project: string; bodies: Array<{ id: string; rev: number; transform: Transform }>; low: Vec3; high: Vec3; cut: boolean };
const KEY = "gary.copied";
let own: Copied | null = null; // for when the browser refuses to store anything

export function copied(): Copied | null {
  try { return (JSON.parse(localStorage.getItem(KEY) ?? "null") as Copied | null) ?? own; } catch { return own; }
}
export function keepCopied(what: Copied) {
  own = what;
  try { localStorage.setItem(KEY, JSON.stringify(what)); } catch { /* this window still has it */ }
}
