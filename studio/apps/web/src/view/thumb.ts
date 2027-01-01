// A small picture of one body, for a list, drawn by the renderer of the view.

import * as THREE from "three";
import type { MeshData } from "@/doc/types";
import type { Stage } from "./Stage";

const WIDE = 96, HIGH = 72;
type Set = { stage: Stage; scene: THREE.Scene; camera: THREE.PerspectiveCamera; paint: THREE.MeshLambertMaterial; ready: Promise<unknown> };
let shared: Set | null = null;
/** One paint for all: the card gets ready for it once, and nobody waits for that. */
function set(stage: Stage) {
  if (shared?.stage === stage) return shared;
  const scene = new THREE.Scene(), key = new THREE.DirectionalLight(0xffffff, 2.4);
  key.position.set(-1, -2, 3);
  scene.add(new THREE.AmbientLight(0xffffff, 1.5), key);
  const camera = new THREE.PerspectiveCamera(28, WIDE / HIGH, 0.1, 1e6), paint = new THREE.MeshLambertMaterial({ side: THREE.DoubleSide }), any = new THREE.Mesh(new THREE.BoxGeometry(), paint);
  scene.add(any);
  const ready = stage.prepare(scene, camera);
  scene.remove(any);
  any.geometry.dispose();
  return (shared = { stage, scene, camera, paint, ready });
}

const made = new WeakMap<MeshData, { color: string; url: string }>();
/** Null when this browser cannot draw it. */
export async function thumb(stage: Stage, mesh: MeshData, color: string): Promise<string | null> {
  const known = made.get(mesh);
  if (known?.color === color) return known.url;
  try {
    const { scene, camera, paint, ready } = set(stage);
    await ready;
    const shape = new THREE.BufferGeometry();
    shape.setAttribute("position", new THREE.BufferAttribute(mesh.positions, 3));
    shape.setAttribute("normal", new THREE.BufferAttribute(mesh.normals, 3));
    shape.setIndex(new THREE.BufferAttribute(mesh.index, 1));
    shape.computeBoundingSphere();
    const { center, radius } = shape.boundingSphere!, body = new THREE.Mesh(shape, paint);
    camera.up.set(0, 0, 1);
    camera.position.set(-0.42, -0.78, 0.55).normalize().multiplyScalar((radius || 1) / Math.sin(THREE.MathUtils.degToRad(12.5))).add(center);
    camera.lookAt(center);
    camera.updateMatrixWorld();
    paint.color.set(color);
    scene.add(body);
    const shot = stage.shoot(scene, camera, WIDE, HIGH);
    scene.remove(body);
    shape.dispose();
    const url = (await shot).toDataURL("image/webp", 0.8);
    made.set(mesh, { color, url });
    return url;
  } catch { return null; }
}

/** The first one made while the program opens, so that nobody waits for it at the first shape. */
export const warmThumb = (stage: Stage) => thumb(stage, { positions: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), normals: new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1]), index: new Uint32Array([0, 1, 2]), edgePoints: new Float32Array(), faces: [], edges: [] }, "#888888");
