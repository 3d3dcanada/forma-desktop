// What is under the pointer: a face, or an edge when the pointer is close to one.

import { FINGER } from "@/ui/small";
import * as THREE from "three";
import type { BodyView } from "./BodyView";
import type { Stage } from "./Stage";

export type Hit = { view: BodyView; point: THREE.Vector3; /** Of the triangle that was hit, in the body's own frame. */ normal: THREE.Vector3; face: string | null; edge: string | null; /** The end of an edge that is close by: `<edge>:start` or `<edge>:end`. */ corner?: string; distance: number };
const EDGE_REACH = 7 * FINGER; // CSS pixels
const AIMED = 20; // CSS pixels: with this reach or more a corner is what is looked for

export function pick(stage: Stage, views: Iterable<BodyView>, clientX: number, clientY: number, want: { edges: boolean; /** How many CSS pixels around a corner mean the corner. */ corners?: number }): Hit | null {
  const caster = stage.ray(clientX, clientY);
  let best: Hit | null = null;
  const near: BodyView[] = [];
  for (const view of views) {
    if (!view.group.visible) continue;
    const hit = view.raycast(caster);
    if (hit && (!best || hit.distance < best.distance)) best = { view, point: hit.point, normal: hit.face?.normal ?? new THREE.Vector3(0, 0, 1), face: view.solidFaceAt(hit.faceIndex ?? -1), edge: null, distance: hit.distance };
    if (want.edges) near.push(view);
  }
  if (!want.edges) return best;
  const rect = stage.renderer.domElement.getBoundingClientRect();
  const x = clientX - rect.left, y = clientY - rect.top;
  let reach = EDGE_REACH;
  for (const view of near) {
    const found = nearestEdge(stage, view, x, y, reach);
    if (!found) continue;
    // An edge behind the surface the pointer is on does not count. The margin lets a silhouette edge win.
    if (best && found.distance > best.distance + stage.pixelSize(found.point) * EDGE_REACH * 3) continue;
    reach = found.pixels;
    best = { view, point: found.point, normal: best?.normal ?? new THREE.Vector3(0, 0, 1), face: best?.view === view ? best.face : null, edge: found.id, distance: found.distance };
  }
  if (want.corners) {
    // The middle half of a short edge is the edge's own: its ends would take all of it.
    const on = want.corners < AIMED && best?.edge ? best.view.edge(best.edge) : undefined, [a, b] = [on?.start, on?.end].map((at) => at && stage.project(new THREE.Vector3(...at).applyMatrix4(best!.view.group.matrix)));
    best = nearestCorner(stage, near, x, y, Math.min(want.corners * FINGER, a && b ? Math.max(3, Math.hypot(a.x - b.x, a.y - b.y) / 4) : Infinity), best) ?? best;
  }
  return best;
}

function nearestCorner(stage: Stage, views: BodyView[], x: number, y: number, reach: number, over: Hit | null): Hit | null {
  let best: Hit | null = null, near = reach;
  for (const view of views) for (const edge of view.entry.edges) for (const end of ["start", "end"] as const) {
    const at = !edge.closed && edge[end];
    if (!at) continue;
    const point = new THREE.Vector3(...at).applyMatrix4(view.group.matrix), spot = stage.project(point), far = Math.hypot(spot.x - x, spot.y - y), distance = point.distanceTo(stage.camera.position);
    if (spot.behind || far >= near - 1e-6 || over && distance > over.distance + stage.pixelSize(point) * reach * 3 || view.clip && view.clip.distanceToPoint(point) < -1e-6) continue;
    near = far;
    best = { view, point, normal: over?.normal ?? new THREE.Vector3(0, 0, 1), face: over?.view === view ? over.face : null, edge: edge.id, corner: `${edge.id}:${end}`, distance };
  }
  return best;
}

function nearestEdge(stage: Stage, view: BodyView, x: number, y: number, reach: number) {
  const matrix = new THREE.Matrix4().multiplyMatrices(stage.camera.projectionMatrix, stage.camera.matrixWorldInverse).multiply(view.group.matrix);
  const m = matrix.elements, points = view.data.edgePoints, w = stage.host.clientWidth / 2, h = stage.host.clientHeight / 2;
  let found: { id: string; pixels: number; point: THREE.Vector3; distance: number } | null = null;
  for (const edge of view.data.edges) {
    let px = 0, py = 0, ok = false;
    for (let i = edge.first; i < edge.first + edge.count; i += 1) {
      const a = points[i * 3], b = points[i * 3 + 1], c = points[i * 3 + 2];
      const depth = m[3] * a + m[7] * b + m[11] * c + m[15];
      const sx = ((m[0] * a + m[4] * b + m[8] * c + m[12]) / depth + 1) * w, sy = (1 - (m[1] * a + m[5] * b + m[9] * c + m[13]) / depth) * h;
      const front = depth > 0;
      if (ok && front) {
        const dx = sx - px, dy = sy - py, l = dx * dx + dy * dy;
        const t = l ? Math.min(1, Math.max(0, ((x - px) * dx + (y - py) * dy) / l)) : 0;
        const pixels = Math.hypot(px + t * dx - x, py + t * dy - y);
        if (pixels < (found?.pixels ?? reach)) {
          const point = new THREE.Vector3().fromArray(points, (i - 1) * 3).lerp(new THREE.Vector3(a, b, c), t).applyMatrix4(view.group.matrix);
          if (view.clip && view.clip.distanceToPoint(point) < -1e-6) { px = sx; py = sy; continue; } // cut away
          found = { id: edge.id, pixels, point, distance: point.distanceTo(stage.camera.position) };
        }
      }
      px = sx; py = sy; ok = front;
    }
  }
  return found;
}
