// The cut: everything on one side of a plane is left out, and what the plane goes through is filled and hatched.
//
// How the filling works, and the hatching, come from three-cad-viewer (src/scene/clipping.ts and
// src/rendering/clip-style.ts), Copyright 2021 Bernhard Walter, MIT; see THIRD-PARTY.md. Where a body is cut open, more
// of its back sides than of its front sides are seen. Counted in the stencil buffer that marks exactly the cut material,
// and one flat sheet per body is painted there. Rewritten here for one plane, bodies that move and change while they are
// cut, and an outline taken from the triangles.

import * as THREE from "three";
import { type BodyView, clipLights } from "./BodyView";
import { corners, type Stage } from "./Stage";

const SPACING = 8; // CSS pixels between two hatch lines
/** Bodies beside each other are hatched differently, as on a drawing. */
const HATCHES = [{ angle: Math.PI / 4, scale: 1 }, { angle: (3 * Math.PI) / 4, scale: 1 }, { angle: Math.PI / 4, scale: 1.6 }, { angle: (3 * Math.PI) / 4, scale: 1.6 }];

const counter = (side: THREE.Side, step: THREE.StencilOp, plane: THREE.Plane) => new THREE.MeshBasicMaterial({
  depthWrite: false, depthTest: false, colorWrite: false, side, clippingPlanes: [plane],
  stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, stencilFail: step, stencilZFail: step, stencilZPass: step,
});

type Cut = { counters: THREE.Mesh[]; cap: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshLambertMaterial>; rim: THREE.LineSegments; shape: THREE.BufferGeometry | null; at: string };

export class Section {
  /** What is on its positive side stays. The same object for good: every material holds it. */
  private plane = new THREE.Plane(new THREE.Vector3(1, 0, 0), 0);
  private on = false;
  private group = new THREE.Group();
  private cuts = new Map<BodyView, Cut>();
  private back = counter(THREE.BackSide, THREE.IncrementWrapStencilOp, this.plane);
  private front = counter(THREE.FrontSide, THREE.DecrementWrapStencilOp, this.plane);
  private line = new THREE.LineBasicMaterial({ color: 0x0b0d12 });
  private spacing = { value: 1 };
  private stop: () => void;

  constructor(private stage: Stage) {
    stage.scene.add(this.group);
    this.stop = stage.onFrame(() => this.follow());
  }

  dispose() {
    this.stop();
    this.set(null);
    this.follow();
    this.group.removeFromParent();
    for (const material of [this.back, this.front, this.line]) material.dispose();
  }

  set(plane: THREE.Plane | null) {
    if (this.on !== (plane !== null)) clipLights(plane && this.plane);
    this.on = plane !== null;
    if (plane) this.plane.copy(plane);
    this.stage.invalidate();
  }

  /** For a picture of the whole part. */
  without(run: () => void) {
    const { on } = this;
    this.on = false;
    this.follow();
    run();
    this.on = on;
  }

  private views() {
    return [...this.stage.bodies.children, ...this.stage.helpers.children].flatMap((group) => (group.userData.view as BodyView | undefined) ?? []);
  }

  /** Before every frame: the bodies on screen may have moved, changed, come or gone since the last one. */
  private follow() {
    const views = this.on ? this.views() : [];
    for (const view of this.views()) view.clip = this.on ? this.plane : null;
    for (const [view, cut] of this.cuts) if (!views.includes(view)) { this.drop(cut); this.cuts.delete(view); }
    views.forEach((view, i) => {
      let cut = this.cuts.get(view);
      if (!cut) this.cuts.set(view, (cut = this.make(i)));
      const box = view.worldBox(), sides = corners(box).map((corner) => this.plane.distanceToPoint(corner)), shown = view.group.visible && view.surface.material.visible && Math.min(...sides) < 0 && Math.max(...sides) > 0;
      for (const part of [...cut.counters, cut.cap, cut.rim]) part.visible = shown;
      if (!shown) return;
      const { geometry } = view.surface;
      for (const mesh of cut.counters) { mesh.geometry = geometry; mesh.matrix.copy(view.group.matrix); }
      cut.cap.material.color.copy(view.surface.material.color);
      const centre = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3()).length();
      this.plane.projectPoint(centre, cut.cap.position);
      cut.cap.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), this.plane.normal);
      cut.cap.scale.setScalar(size);
      cut.cap.updateMatrix();
      const at = `${this.plane.normal.toArray()} ${this.plane.constant} ${view.group.matrix.elements}`;
      if (cut.shape === geometry && cut.at === at) return;
      cut.shape = geometry;
      cut.at = at;
      cut.rim.geometry.dispose();
      cut.rim.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(slice(geometry, view.group.matrix, this.plane), 3));
    });
    if (views.length) this.spacing.value = this.stage.pixelSize(this.stage.controls.target) * SPACING;
  }

  private make(i: number): Cut {
    const order = 10 + i * 3; // after every surface, and one body after the other: they share the buffer
    const counters = [this.back, this.front].map((material) => {
      const mesh = new THREE.Mesh(new THREE.BufferGeometry(), material);
      mesh.matrixAutoUpdate = false;
      mesh.renderOrder = order;
      mesh.frustumCulled = false;
      return mesh;
    });
    const material = new THREE.MeshLambertMaterial({
      side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
      stencilWrite: true, stencilRef: 0, stencilFunc: THREE.NotEqualStencilFunc, stencilFail: THREE.ReplaceStencilOp, stencilZFail: THREE.ReplaceStencilOp, stencilZPass: THREE.ReplaceStencilOp,
    });
    hatch(material, this.spacing, HATCHES[i % HATCHES.length]);
    const cap = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), material);
    cap.renderOrder = order + 1;
    cap.matrixAutoUpdate = false;
    cap.onAfterRender = (renderer) => renderer.clearStencil();
    const rim = new THREE.LineSegments(new THREE.BufferGeometry(), this.line);
    rim.renderOrder = order + 2;
    rim.frustumCulled = false;
    this.group.add(...counters, cap, rim);
    return { counters, cap, rim, shape: null, at: "" };
  }

  private drop(cut: Cut) {
    this.group.remove(...cut.counters, cut.cap, cut.rim);
    cut.cap.geometry.dispose();
    cut.cap.material.dispose();
    cut.rim.geometry.dispose();
  }
}

/** Lines at a fixed distance on the screen, drawn into the colour before the light falls on it. */
function hatch(material: THREE.MeshLambertMaterial, spacing: { value: number }, { angle, scale }: (typeof HATCHES)[number]) {
  const swap = (source: string, anchor: string, text: string) => {
    if (!source.includes(anchor)) throw new Error(`The hatching does not fit this three.js: ${anchor} is missing.`);
    return source.replace(anchor, text);
  };
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, { uSpacing: spacing, uAcross: { value: new THREE.Vector2(-Math.sin(angle), Math.cos(angle)).divideScalar(scale) } });
    shader.vertexShader = `varying vec2 vOnCap;\n${swap(shader.vertexShader, "#include <begin_vertex>", "#include <begin_vertex>\n  vOnCap = position.xy * length( modelMatrix[ 0 ].xyz );")}`;
    shader.fragmentShader = `uniform float uSpacing;\nuniform vec2 uAcross;\nvarying vec2 vOnCap;\n${swap(shader.fragmentShader, "#include <color_fragment>", `#include <color_fragment>
  {
    float t = dot( vOnCap, uAcross ) / max( uSpacing, 1e-9 );
    float wide = max( fwidth( t ), 1e-6 );
    float line = 1.0 - smoothstep( 0.0, 1.0, ( 0.5 - abs( fract( t ) - 0.5 ) ) / wide );
    line *= smoothstep( 2.0, 4.0, 1.0 / wide ); // seen from the side they would run together
    float light = dot( diffuseColor.rgb, vec3( 0.2126, 0.7152, 0.0722 ) );
    vec3 ink = light > 0.2 ? diffuseColor.rgb * 0.35 : mix( diffuseColor.rgb, vec3( 1.0 ), 0.55 );
    diffuseColor.rgb = mix( diffuseColor.rgb, ink, line );
  }`)}`;
  };
}

/** Where a plane goes through a body: two points for every triangle it crosses, in the world. */
export function slice(geometry: THREE.BufferGeometry, matrix: THREE.Matrix4, plane: THREE.Plane): number[] {
  const own = plane.clone().applyMatrix4(matrix.clone().invert()), { x, y, z } = own.normal, points = geometry.getAttribute("position").array, index = geometry.getIndex()!.array, out: number[] = [];
  const off = (i: number) => points[i * 3] * x + points[i * 3 + 1] * y + points[i * 3 + 2] * z + own.constant, e = matrix.elements;
  const add = (i: number, j: number, a: number, b: number) => {
    const t = a / (a - b), at = (n: number) => points[i * 3 + n] + (points[j * 3 + n] - points[i * 3 + n]) * t, [px, py, pz] = [at(0), at(1), at(2)];
    out.push(e[0] * px + e[4] * py + e[8] * pz + e[12], e[1] * px + e[5] * py + e[9] * pz + e[13], e[2] * px + e[6] * py + e[10] * pz + e[14]);
  };
  for (let t = 0; t < index.length; t += 3) {
    const [i, j, k] = [index[t], index[t + 1], index[t + 2]], [a, b, c] = [off(i), off(j), off(k)];
    if (a >= 0 === b >= 0 && b >= 0 === c >= 0) continue;
    if (a >= 0 !== b >= 0) add(i, j, a, b);
    if (b >= 0 !== c >= 0) add(j, k, b, c);
    if (c >= 0 !== a >= 0) add(k, i, c, a);
  }
  return out;
}
