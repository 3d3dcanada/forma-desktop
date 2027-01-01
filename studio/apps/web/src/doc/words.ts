// What an agent just did, in the words a person would use. The service names a step after its kind, "Added hole";
// with the document from before and after it can say how big and where.

import { SHAPES } from "./shapes";
import type { Change, Doc, Entry, Feature, Vec3 } from "./types";

const mm = (value: unknown) => String(Math.round(Number(value) * 100) / 100);
const across = (radius: unknown) => mm(Number(radius) * 2);

/** Which side of a body a point of its surface is on, for a body that is not turned. */
function side(entry: Entry, at: Vec3 = [0, 0, 0]) {
  const { bbox_min: low, bbox_max: high } = entry.measured, names = [["left", "right"], ["front", "back"], ["bottom", "top"]];
  let best = "", least = 0.05;
  for (const axis of [2, 1, 0]) for (const [end, value] of [[1, high[axis]], [0, low[axis]]]) if (Math.abs(at[axis] - value) < least) { least = Math.abs(at[axis] - value); best = names[axis][end]; }
  return best && `, ${best} face`;
}

function said(feature: Feature, entry: Entry): string | null {
  const { type, params: p, mode } = feature, edges = feature.target?.edges?.length, many = edges === 1 ? "1 edge" : `${edges} edges`;
  if (type === "hole") return `Added ${p.size ? `an ${p.size}` : `a ${mm(p.diameter)} mm`} ${p.kind && p.kind !== "plain" ? `${({ counterbore: "counterbored", countersink: "countersunk", tapped: "tapped", insert: "insert" } as Record<string, string>)[String(p.kind)] ?? ""} ` : ""}hole${side(entry, feature.transform?.pos)}`;
  if (type === "fillet" && edges) return `Rounded ${many}, ${mm(p.size)} mm`;
  if (type === "chamfer" && edges) return `Chamfered ${many}, ${mm(p.size)}${p.size2 ? ` and ${mm(p.size2)}` : ""} mm${p.angle ? ` at ${mm(p.angle)}°` : ""}`;
  if (type === "without") return (feature.target?.faces?.length ?? 1) > 1 ? `Took ${feature.target!.faces!.length} sides away` : "Took a side away";
  if (type === "shell") return `Hollowed it out, walls ${mm(p.thickness)} mm`;
  if (type === "pushpull") return `${Number(p.distance) < 0 ? "Pushed" : "Pulled"} a side ${mm(Math.abs(Number(p.distance)))} mm`;
  if (type === "reshape") return (feature.target?.corners?.length ?? 1) > 1 ? `Moved ${feature.target!.corners!.length} corners` : "Moved a corner";
  const name = SHAPES.find((shape) => shape.type === type)?.label.toLowerCase();
  if (!name) return null;
  const size = Array.isArray(p.size) ? p.size.map(mm).join(" x ") : p.radius !== undefined ? `${across(p.radius)}${p.height !== undefined ? ` x ${mm(p.height)}` : ""}` : null;
  return size && `${mode === "cut" ? "Cut" : "Added"} a ${size} mm ${name}${mode === "cut" ? " out" : ""}`;
}

export function inWords(change: Change, before: Doc, after: Doc, entries: ReadonlyMap<string, Entry>): string {
  if (change.changed.length !== 1) return change.label;
  const [id] = change.changed, now = after.bodies.find((body) => body.id === id), was = before.bodies.find((body) => body.id === id), entry = entries.get(id);
  const fresh = now?.features?.filter((feature) => !was?.features?.some((old) => old.id === feature.id)) ?? [];
  if (!entry || fresh.length !== 1) return change.label;
  const plain = `added ${fresh[0].type.replaceAll("_", " ")}`;
  return change.label.toLowerCase() === plain ? said(fresh[0], entry) ?? change.label : change.label; // an agent that said it in its own words keeps them
}
