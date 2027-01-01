// The corners of a body: where straight edges end. A corner goes by the first edge that ends in it, so that it has one name.

import type { Vec3 } from "@/doc/types";
import type { BodyView } from "./BodyView";
import { edgesOf } from "./plane";

const near = (a: Vec3, b: Vec3) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) < 1e-3;

/** Where a corner is, in the body's own frame. */
export function cornerOf(view: BodyView, id: string): Vec3 | null {
  const [edge, end] = id.split(":");
  return view.edge(edge)?.[end as "start" | "end"] ?? null;
}
export function cornerAt(view: BodyView, at: Vec3, reach = 1e-3): string | null {
  let best: { id: string; far: number } | null = null;
  for (const edge of view.entry.edges) for (const end of ["start", "end"] as const) {
    const spot = !edge.closed && edge[end], far = spot ? Math.hypot(spot[0] - at[0], spot[1] - at[1], spot[2] - at[2]) : Infinity;
    if (far <= reach && far < (best?.far ?? Infinity) - 1e-6) best = { id: `${edge.id}:${end}`, far };
  }
  return best?.id ?? null;
}
/** The corners of a flat side between straight edges, one after the other around it, or null where it has another edge. */
export function cornersAround(view: BodyView, face: string): Vec3[] | null {
  const edges = edgesOf(view, face).flatMap((id) => view.edge(id) ?? []), left = edges.filter((edge) => edge.curveType === "line" && edge.start && edge.end);
  if (view.face(face)?.surfaceType !== "plane" || left.length < 3) return null;
  // The rim is the ring with the longest way round; those of holes are inside it.
  const rings: Vec3[][] = [];
  while (left.length) {
    const first = left.pop()!, ring: Vec3[] = [first.start!, first.end!];
    for (let next = 0; next >= 0; ) {
      next = left.findIndex((edge) => near(edge.start!, ring.at(-1)!) || near(edge.end!, ring.at(-1)!));
      if (next >= 0) { const [edge] = left.splice(next, 1); ring.push(near(edge.start!, ring.at(-1)!) ? edge.end! : edge.start!); }
    }
    if (near(ring[0], ring.at(-1)!)) rings.push(ring.slice(0, -1));
    else return null; // a round edge is part of the rim
  }
  const round = (ring: Vec3[]) => ring.reduce((sum, at, i) => sum + Math.hypot(...at.map((value, k) => value - ring[(i + 1) % ring.length][k])), 0);
  return rings.sort((a, b) => round(b) - round(a))[0] ?? null;
}
