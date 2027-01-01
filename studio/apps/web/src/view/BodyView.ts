// One body on screen: its surface, its edges, and what is lit up on it.

import * as THREE from "three";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import { acceleratedRaycast, computeBoundsTree, disposeBoundsTree, type MeshBVH } from "three-mesh-bvh";
import type { Body, Entry, MeshData, Transform } from "@/doc/types";

THREE.BufferGeometry.prototype.computeBoundsTree = computeBoundsTree;
THREE.BufferGeometry.prototype.disposeBoundsTree = disposeBoundsTree;
THREE.Mesh.prototype.raycast = acceleratedRaycast;

export type Tone = "hover" | "picked" | "warn" | "offer";
const TONES: Record<Tone, { color: number; opacity: number; width: number }> = {
  hover: { color: 0x7fe9df, opacity: 0.28, width: 3 },
  picked: { color: 0x04d9c4, opacity: 0.55, width: 4 },
  warn: { color: 0xffa726, opacity: 0.7, width: 4 },
  offer: { color: 0x04d9c4, opacity: 0.12, width: 2.5 }, // what an open command could take
};

// Shared and never disposed: dropping the last user of a material drops its shader, and the next one compiles it again.
const PATCH = mapTones((tone) => new THREE.MeshBasicMaterial({ color: tone.color, transparent: true, opacity: tone.opacity, depthWrite: false }));
const STROKE = mapTones((tone) => new LineMaterial({ color: tone.color, linewidth: tone.width }));
const THICK = 1500;
const OUTLINE = new LineMaterial({ color: TONES.picked.color, linewidth: 2.5 });

function mapTones<T>(make: (tone: (typeof TONES)[Tone]) => T) {
  return { hover: make(TONES.hover), picked: make(TONES.picked), warn: make(TONES.warn), offer: make(TONES.offer) } satisfies Record<Tone, T>;
}

/** What a hole looks like: grey glass with stripes over it. */
const HOLE = "#aab2bd";
function surfaceMaterial() {
  const material = new THREE.MeshLambertMaterial({ polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }), hole = { value: 0 };
  material.userData.hole = hole;
  material.onBeforeCompile = (shader) => {
    shader.uniforms.hole = hole;
    shader.fragmentShader = `uniform float hole;\n${shader.fragmentShader}`.replace("#include <opaque_fragment>", "if (hole > 0.5) diffuseColor.a = mod(gl_FragCoord.x + gl_FragCoord.y, 16.0) < 8.0 ? 0.5 : 0.22;\n#include <opaque_fragment>");
  };
  return material;
}
const BOTH = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }); // never drawn: for rays from the inside
const lineMaterial = () => new THREE.LineBasicMaterial({ color: 0x000000 });
// Kept for good for the same reason, so that a project that was empty has its first body without a wait.
const KEPT = { surface: surfaceMaterial(), line: lineMaterial() };

function clip(materials: THREE.Material[], planes: THREE.Plane[]) {
  for (const material of materials) { material.clippingPlanes = planes; material.needsUpdate = true; }
}
/** The same for what lights up on any body. */
export const clipLights = (plane: THREE.Plane | null) => clip([OUTLINE, ...Object.values(PATCH), ...Object.values(STROKE)], plane ? [plane] : []);

/** One of each thing a body is drawn with, for getting the graphics card ready. */
export function samples(): THREE.Object3D[] {
  const three = (name: string, values: number[]) => [name, new THREE.Float32BufferAttribute(values, 3)] as const;
  const triangle = new THREE.BufferGeometry().setAttribute(...three("position", [0, 0, 0, 1, 0, 0, 0, 1, 0])).setAttribute(...three("normal", [0, 0, 1, 0, 0, 1, 0, 0, 1])).setIndex([0, 1, 2]);
  const line = new THREE.BufferGeometry().setAttribute(...three("position", [0, 0, 0, 1, 0, 0])).setIndex([0, 1]);
  const patch = new THREE.BufferGeometry().setAttribute(...three("position", [0, 0, 0, 1, 0, 0, 0, 1, 0]));
  return [new THREE.Mesh(triangle, KEPT.surface), new THREE.LineSegments(line, KEPT.line), new THREE.Mesh(patch, PATCH.hover), ...[STROKE.hover, OUTLINE].map((material) => new LineSegments2(new LineSegmentsGeometry().setPositions([0, 0, 0, 1, 0, 0]), material))];
}

/** Degrees about the fixed X, then Y, then Z axis, then the move: the order the service uses. */
export function placement(transform: Transform, out = new THREE.Matrix4()) {
  const [x, y, z] = transform.rot.map(THREE.MathUtils.degToRad);
  return out.compose(new THREE.Vector3(...transform.pos), new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z, "ZYX")), new THREE.Vector3(1, 1, 1));
}

export function transformOf(matrix: THREE.Matrix4): Transform {
  const position = new THREE.Vector3(), turn = new THREE.Quaternion();
  matrix.decompose(position, turn, new THREE.Vector3());
  const euler = new THREE.Euler().setFromQuaternion(turn, "ZYX");
  const tidy = (value: number) => { const r = Math.round(value * 1e6) / 1e6; return Object.is(r, -0) ? 0 : r; };
  return { pos: position.toArray().map(tidy) as Transform["pos"], rot: [euler.x, euler.y, euler.z].map((v) => tidy(THREE.MathUtils.radToDeg(v))) as Transform["rot"] };
}

export class BodyView {
  readonly group = new THREE.Group();
  readonly surface: THREE.Mesh<THREE.BufferGeometry, THREE.MeshLambertMaterial>;
  readonly lines: THREE.LineSegments<THREE.BufferGeometry, THREE.LineBasicMaterial>;
  data!: MeshData;
  entry!: Entry;
  body!: Body;
  private outline: LineSegments2 | null = null;
  private outlined: MeshData | null = null;
  private edgeColor = new THREE.Color();
  private shown = "";
  private lit = new Map<Tone, THREE.Object3D[]>();
  private glowUntil = 0;
  private over = false; // the pointer is on this scanned shape
  private cutBy: THREE.Plane | null = null;
  private stands = new THREE.Matrix4(); // where the document has it
  private aside = new THREE.Vector3(); // and how far it is held off that place, to look between the parts

  constructor(readonly id: string) {
    this.surface = new THREE.Mesh(new THREE.BufferGeometry(), surfaceMaterial());
    this.lines = new THREE.LineSegments(new THREE.BufferGeometry(), lineMaterial());
    this.surface.userData.body = id;
    this.group.add(this.surface, this.lines);
    this.group.userData.view = this;
    this.group.matrixAutoUpdate = false;
  }

  update(body: Body, entry: Entry, data: MeshData, edgeColor: THREE.Color) {
    this.body = body;
    this.entry = entry;
    this.setShape(data);
    this.group.visible = body.visible;
    this.setTransform(body.transform);
    const { material } = this.surface, hole = Boolean(body.hole);
    material.color.set(hole ? HOLE : body.color);
    if (material.transparent !== hole) { material.transparent = hole; material.depthWrite = !hole; material.userData.hole.value = Number(hole); material.needsUpdate = true; }
    this.edgeColor = edgeColor;
    if (!this.outlined) this.lines.material.color.copy(edgeColor);
  }

  /** Also used to put a preview on screen; the next update() brings the real shape back. */
  setShape(data: MeshData) {
    if (this.data === data) return;
    this.data = data;
    const old = this.surface.geometry;
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(data.positions, 3));
    geometry.setAttribute("normal", new THREE.BufferAttribute(data.normals, 3));
    geometry.setIndex(new THREE.BufferAttribute(data.index, 1));
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();
    this.surface.geometry = geometry;
    old.disposeBoundsTree?.();
    old.dispose();
    this.lines.geometry.dispose();
    this.lines.geometry = new THREE.BufferGeometry();
    this.lines.geometry.setAttribute("position", new THREE.BufferAttribute(data.edgePoints, 3));
    const index = new Uint32Array(data.edges.reduce((sum, edge) => sum + Math.max(0, edge.count - 1), 0) * 2);
    let at = 0;
    for (const { first, count } of data.edges) for (let i = first; i < first + count - 1; i += 1) { index[at++] = i; index[at++] = i + 1; }
    this.lines.geometry.setIndex(new THREE.BufferAttribute(index, 1));
    this.shown = "";
    this.light("hover", [], []);
    this.light("picked", [], []);
    this.light("offer", [], []);
    if (this.outlined) this.selected = true;
  }

  setTransform(transform: Transform) {
    placement(transform, this.stands);
    this.shift(this.aside);
  }
  /** Show the body beside its place. */
  shift(by: THREE.Vector3) {
    this.aside.copy(by);
    this.group.matrix.makeTranslation(by).multiply(this.stands);
    this.group.matrixWorldNeedsUpdate = true;
  }

  get localBox() {
    return this.surface.geometry.boundingBox as THREE.Box3;
  }

  /** The world box, from the corners of the body's own box. Exact when the body is not turned. */
  worldBox() {
    return this.localBox.clone().applyMatrix4(this.group.matrix);
  }

  face(id: string) { return this.entry.faces.find((face) => face.id === id); }
  edge(id: string) { return this.entry.edges.find((edge) => edge.id === id); }
  faceAt(triangle: number) {
    const part = this.data.faces.find((face) => triangle >= face.first && triangle < face.first + face.count);
    return part?.id;
  }
  /** The same, or null on the free form of a scanned shape: that is no face to take hold of. */
  solidFaceAt(triangle: number) {
    const id = this.faceAt(triangle);
    return id && !(this.entry.mesh && this.face(id)?.surfaceType === "scan") ? id : null;
  }
  edgePoints(id: string) {
    const part = this.data.edges.find((edge) => edge.id === id);
    return part ? Array.from({ length: part.count }, (_, i) => new THREE.Vector3().fromArray(this.data.edgePoints, (part.first + i) * 3)) : [];
  }

  /** Every edge as separate straight pieces, two points each. */
  private pieces() {
    const { edges, edgePoints } = this.data, out = new Float32Array(edges.reduce((sum, edge) => sum + Math.max(0, edge.count - 1), 0) * 6);
    let at = 0;
    for (const { first, count } of edges) for (let i = first; i < first + count - 1; i += 1, at += 6) for (let n = 0; n < 6; n += 1) out[at + n] = edgePoints[i * 3 + n];
    return out;
  }

  /** Sort the triangles for fast picking. Done ahead of time while the window rests, or else at the first pick. */
  prepare() {
    // `indirect` leaves the triangles in the order the faces count on.
    if (!this.surface.geometry.boundsTree) this.surface.geometry.computeBoundsTree({ indirect: true });
  }

  get ready() { return Boolean(this.surface.geometry.boundsTree); }

  raycast(caster: THREE.Raycaster) {
    this.prepare();
    const cut = this.cutBy;
    caster.firstHitOnly = !cut;
    this.group.updateMatrixWorld();
    const hits = caster.intersectObject(this.surface, false);
    if (!cut || !hits.length) return hits[0] ?? null;
    // Only what is left of the body counts. Where the ray comes out of the cut-away part inside the body, it lands on the cut.
    const { origin, direction } = caster.ray, start = cut.distanceToPoint(origin), change = cut.normal.dot(direction), at = Math.abs(change) < 1e-12 ? Infinity : -start / change;
    if (start >= 0) return hits.find((hit) => at < 0 || hit.distance <= at) ?? null;
    if (at < 0) return null;
    if (hits.filter((hit) => hit.distance < at).length % 2) return { ...hits[0], distance: at, point: caster.ray.at(at, new THREE.Vector3()), faceIndex: -1 };
    return hits.find((hit) => hit.distance >= at) ?? null;
  }

  /** The way into the solid at a place on a face, by the mesh. */
  inwardAt(at: THREE.Vector3, id: string) {
    const part = this.data.faces.find((face) => face.id === id), { index, positions, normals } = this.data, corner = new THREE.Vector3();
    if (!part) return null;
    let best = -1, least = Infinity;
    for (let i = part.first * 3; i < (part.first + part.count) * 3; i += 1) { const far = corner.fromArray(positions, index[i] * 3).distanceToSquared(at); if (far < least) { least = far; best = index[i]; } }
    return best < 0 ? null : new THREE.Vector3().fromArray(normals, best * 3).normalize().negate();
  }
  /** Where a line from a place on the surface, going inward, leaves the solid. In the body's own frame. */
  behind(from: THREE.Vector3, way: THREE.Vector3) {
    this.prepare();
    const caster = new THREE.Raycaster(from.clone().addScaledVector(way, 0.02), way), probe = new THREE.Mesh(this.surface.geometry, BOTH);
    caster.firstHitOnly = true;
    const hit = caster.intersectObject(probe, false)[0], face = hit && this.faceAt(hit.faceIndex ?? -1);
    return face ? { at: hit.point, face } : null;
  }

  /** Which way is out of the solid at the place of the surface nearest to a point. */
  outwardNear(at: THREE.Vector3) {
    this.prepare();
    const hit = (this.surface.geometry.boundsTree as MeshBVH).closestPointToPoint(at), way = new THREE.Vector3(0, 0, 1);
    return hit ? way.fromArray(this.data.normals, this.data.index[hit.faceIndex * 3] * 3) : way;
  }

  /** Not drawn, but still there to be picked: a preview stands in its place. */
  set unseen(unseen: boolean) {
    this.surface.material.visible = !unseen;
    this.drawEdges();
  }

  /** The thin edges and the outline of a selected body: never both, and neither behind a preview. */
  private drawEdges() {
    const seen = this.surface.material.visible;
    this.lines.visible = seen && !this.outline;
    if (this.outline) this.outline.visible = seen;
  }

  set selected(selected: boolean) {
    if ((this.outlined === this.data) === selected) return;
    this.outlined = selected ? this.data : null;
    this.tint();
    this.outline?.removeFromParent();
    this.outline?.geometry.dispose();
    this.outline = null;
    this.lines.material.color.copy(this.edgeColor);
    this.drawEdges();
    if (!selected) return;
    const pieces = this.pieces();
    // Thick lines are slow to draw by the thousand. A body with that many edges gets thin blue ones.
    if (pieces.length > THICK * 6) { this.lines.material.color.set(TONES.picked.color); return; }
    this.outline = new LineSegments2(new LineSegmentsGeometry().setPositions(pieces), OUTLINE);
    this.outline.raycast = () => {};
    this.group.add(this.outline);
    this.drawEdges();
  }

  /** Its edges light up. The surface hardly changes, so the colour a person gave it stays that colour. A scanned shape has
   * no edges, so there the surface has to say it, and also that the pointer is on it: a second skin over that many
   * triangles would be slow to draw. */
  private tint() {
    const { material } = this.surface, selected = this.outlined !== null, bare = !this.data.edges.length;
    material.emissive.set(selected || this.over ? 0x0a4a44 : 0x000000);
    material.emissiveIntensity = selected ? (bare ? 0.35 : 0.12) : this.over ? 0.2 : 0;
  }

  get clip() { return this.cutBy; }
  /** Leave out what is behind a plane. The plane may be moved afterwards. */
  set clip(plane: THREE.Plane | null) {
    if (this.cutBy === plane) return;
    this.cutBy = plane;
    const planes = plane ? [plane] : [];
    this.surface.material.side = plane ? THREE.DoubleSide : THREE.FrontSide;
    clip([this.surface.material, this.lines.material], planes);
  }

  /** A short glow on a body somebody else just changed. Returns true while it still needs frames. */
  glow(now: number) {
    const left = this.glowUntil - now;
    if (left <= 0) return false;
    this.surface.material.emissive.set(0xffd166);
    this.surface.material.emissiveIntensity = 0.55 * Math.min(1, left / 700);
    return true;
  }
  startGlow(ms = 1400) { this.glowUntil = performance.now() + ms; }

  light(tone: Tone, faces: string[], edges: string[]) {
    const key = `${tone}|${faces.join()}|${edges.join()}`;
    if (tone === "hover" && key === this.shown) return;
    if (tone === "hover") this.shown = key;
    for (const old of this.lit.get(tone) ?? []) {
      old.removeFromParent();
      if (old instanceof THREE.Mesh) old.geometry.dispose();
    }
    const made: THREE.Object3D[] = [], whole = tone === "hover" && Boolean(this.entry?.mesh) && faces.length === this.data.faces.length;
    if (this.over !== whole && tone === "hover") { this.over = whole; this.tint(); }
    if (faces.length && !whole) {
      const parts = faces.flatMap((id) => this.data.faces.find((face) => face.id === id) ?? []), index = new Uint32Array(parts.reduce((sum, part) => sum + part.count * 3, 0));
      parts.reduce((at, { first, count }) => { index.set(this.data.index.subarray(first * 3, (first + count) * 3), at); return at + count * 3; }, 0);
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", this.surface.geometry.getAttribute("position"));
      geometry.setIndex(new THREE.BufferAttribute(index, 1));
      const patch = new THREE.Mesh(geometry, PATCH[tone]);
      patch.raycast = () => {};
      made.push(patch);
    }
    if (edges.length) {
      const points = edges.flatMap((id) => { const line = this.edgePoints(id); return line.slice(1).flatMap((point, i) => [...line[i].toArray(), ...point.toArray()]); });
      if (points.length) {
        const line = new LineSegments2(new LineSegmentsGeometry().setPositions(points), STROKE[tone]);
        line.renderOrder = 2;
        line.raycast = () => {};
        made.push(line);
      }
    }
    if (made.length) this.group.add(...made);
    this.lit.set(tone, made);
  }

  dispose() {
    this.group.removeFromParent();
    for (const list of this.lit.values()) for (const object of list) if (object instanceof THREE.Mesh) object.geometry.dispose();
    this.surface.geometry.disposeBoundsTree?.();
    this.surface.geometry.dispose();
    this.surface.material.dispose();
    this.lines.geometry.dispose();
    this.lines.material.dispose();
  }
}
