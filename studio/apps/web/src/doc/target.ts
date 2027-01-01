// How a step points at a face or an edge: by its id now, and by what it looks like, so that the service still finds
// it after the shape has changed.

import type { Edge, Entry, Face, Target } from "./types";

const face = (item: Face) => ({ selector: item.id, fingerprint: { center: item.center, surfaceType: item.surfaceType, area: item.area } });
const edge = (item: Edge) => ({ selector: item.id, fingerprint: { center: item.center, length: item.length } });

export function faceTarget(entry: Entry, id: string): Target | null {
  const found = entry.faces.find((item) => item.id === id);
  return found ? face(found) : null;
}
export function facesTarget(entry: Entry, ids: string[]): Target | null {
  const found = ids.flatMap((id) => entry.faces.find((item) => item.id === id) ?? []);
  return found.length === ids.length && found.length ? { faces: found.map(face) } : null;
}
export function edgeTarget(entry: Entry, ids: string[]): Target | null {
  const found = ids.flatMap((id) => entry.edges.find((item) => item.id === id) ?? []);
  return found.length === ids.length && found.length ? { edges: found.map(edge) } : null;
}
