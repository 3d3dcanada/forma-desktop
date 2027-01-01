// One thing by itself, large, in its own colours: what a form with sizes is going to make. It lies on a print bed with a line
// every centimetre, in the light of the part maker on 3d3d.ca, and turns with a finger or the mouse.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import type { MeshData } from "@/doc/types";

type LookPart = { data: MeshData; color: string };
const FROM = new THREE.Vector3(-0.324, -0.727, 0.606).normalize();
/** Without a graphics card one frame of the full look holds the page for seconds: there it gets plain light and no shadow. maker-pictures.mjs asks for the full one. */
function weak(renderer: THREE.WebGLRenderer) {
  const gl = renderer.getContext(), info = gl.getExtension("WEBGL_debug_renderer_info");
  return !("fullLook" in document.documentElement.dataset) && /swiftshader|llvmpipe|software|basic render/i.test(String(info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : ""));
}
const TILE = 50, PX = 512; // mm of the bed in one picture of it

function square(px: number, paint: (on: CanvasRenderingContext2D) => void) {
  const canvas = Object.assign(document.createElement("canvas"), { width: px, height: px });
  paint(canvas.getContext("2d")!);
  return new THREE.CanvasTexture(canvas);
}
/** Five centimetres of powder-coated steel. */
const steel = () => square(PX, (on) => {
  const dots = on.createImageData(PX, PX);
  for (let i = 0; i < dots.data.length; i += 4) { const n = 116 + (Math.random() - 0.5) * 34 + (Math.random() < 0.012 ? 46 : 0); dots.data.set([n * 0.93, n, n * 1.05, 255], i); }
  on.putImageData(dots, 0, 0);
  for (let i = 0; i < 5; i += 1) {
    on.strokeStyle = i ? "rgba(255,255,255,0.34)" : "rgba(255,255,255,0.72)";
    on.lineWidth = i ? 2.2 : 4;
    for (const at of i ? [(i * PX) / 5] : [0, PX]) { on.beginPath(); on.moveTo(at, 0); on.lineTo(at, PX); on.moveTo(0, at); on.lineTo(PX, at); on.stroke(); }
  }
});

export class Look {
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(28, 1, 0.5, 20000);
  private renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  private controls: OrbitControls;
  private parts = new THREE.Group();
  private key = new THREE.DirectionalLight(0xffffff, 1.7);
  private rim = new THREE.DirectionalLight(0xffffff, 5);
  private map = steel();
  private plain = weak(this.renderer);
  private bed = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), this.plain ? new THREE.MeshLambertMaterial({ map: this.map, color: 0xc3cdd2 }) : new THREE.MeshStandardMaterial({ map: this.map, roughness: 0.86, metalness: 0.25, envMapIntensity: 0.4, color: 0xc3cdd2 }));
  private ball = new THREE.Sphere(new THREE.Vector3(), 1);
  private resizer: ResizeObserver;
  private pending = 0;

  constructor(private host: HTMLElement) {
    this.camera.up.set(0, 0, 1);
    this.camera.position.copy(FROM);
    this.renderer.setPixelRatio(this.plain ? 1 : Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.domElement.setAttribute("aria-hidden", "true");
    host.append(this.renderer.domElement);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    Object.assign(this.controls, { enableDamping: false, enablePan: false, enableZoom: false });
    this.controls.maxPolarAngle = Math.PI * 0.49; // the bed is under it
    this.controls.addEventListener("change", this.draw);
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    if (this.plain) this.scene.add(new THREE.AmbientLight(0xffffff, 1.4));
    else {
      this.renderer.shadowMap.enabled = true;
      const maker = new THREE.PMREMGenerator(this.renderer);
      this.scene.environment = maker.fromScene(new RoomEnvironment(), 0.04).texture;
      this.scene.environmentIntensity = 0.62;
      this.scene.environmentRotation.x = Math.PI / 2; // up is Z here
      maker.dispose();
      this.map.anisotropy = Math.min(8, this.renderer.capabilities.getMaxAnisotropy());
    }
    this.map.wrapS = this.map.wrapT = THREE.RepeatWrapping;
    this.map.colorSpace = THREE.SRGBColorSpace;
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(1024, 1024);
    this.key.shadow.radius = 5;
    this.bed.receiveShadow = true;
    this.bed.visible = false;
    this.scene.add(this.key, this.key.target, this.rim, this.rim.target, this.camera, this.bed, this.parts);
    this.resizer = new ResizeObserver(() => this.fit());
    this.resizer.observe(host);
  }

  /** `beside`: they are printed apart, so they lie in a row. Otherwise they stand where they are made. The eye stays where the person turned it. */
  show(parts: LookPart[], beside: boolean) {
    this.clear();
    const row = new THREE.Box3();
    for (const { data, color } of parts) {
      const shape = new THREE.BufferGeometry();
      shape.setAttribute("position", new THREE.BufferAttribute(data.positions, 3));
      shape.setAttribute("normal", new THREE.BufferAttribute(data.normals, 3));
      shape.setIndex(new THREE.BufferAttribute(data.index, 1));
      shape.computeBoundingBox();
      const mesh = new THREE.Mesh(shape, this.plain ? new THREE.MeshLambertMaterial({ color }) : new THREE.MeshPhysicalMaterial({ color, roughness: 0.52, clearcoat: 0.15, clearcoatRoughness: 0.5 })), box = shape.boundingBox!.clone();
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.position.x = beside && !row.isEmpty() ? row.max.x + 10 - box.min.x : 0;
      row.union(box.translate(mesh.position));
      this.parts.add(mesh);
    }
    row.getBoundingSphere(this.ball);
    const { center, radius } = this.ball, wide = 24 * radius;
    this.bed.visible = true;
    this.bed.scale.set(wide, wide, 1);
    this.bed.position.set(center.x, center.y, row.min.z - 0.02);
    this.map.repeat.set(wide / TILE, wide / TILE);
    this.map.offset.set(-wide / TILE / 2, -wide / TILE / 2); // a line runs through the middle
    this.scene.fog = new THREE.Fog(getComputedStyle(this.host).backgroundColor, 1, 2); // where the bed ends
    this.fit();
    return row.getSize(new THREE.Vector3()).toArray();
  }

  private fit() {
    const { clientWidth: wide, clientHeight: tall } = this.host;
    if (!wide || !tall) return;
    this.renderer.setSize(wide, tall);
    this.camera.aspect = wide / tall;
    const half = THREE.MathUtils.degToRad(this.camera.fov / 2), away = (this.ball.radius * 1.02) / Math.sin(Math.min(half, Math.atan(Math.tan(half) * this.camera.aspect)));
    const from = this.camera.position.clone().sub(this.controls.target).normalize();
    this.controls.target.copy(this.ball.center);
    this.camera.position.copy(this.ball.center).addScaledVector(from, away);
    this.camera.near = away / 50;
    this.camera.far = away + 30 * this.ball.radius;
    if (this.scene.fog instanceof THREE.Fog) Object.assign(this.scene.fog, { near: away + 1.2 * this.ball.radius, far: away + 6 * this.ball.radius });
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.draw();
  }

  private draw = () => { this.pending ||= requestAnimationFrame(() => { this.pending = 0; this.light(); this.renderer.render(this.scene, this.camera); }); };

  /** The lights stand still for the eye, as when a thing is turned in the hand. */
  private light() {
    const { center, radius } = this.ball, turn = this.camera.quaternion;
    for (const [light, x, y, z] of [[this.key, -3, 3.6, 2.6], [this.rim, 3.4, 1.4, -2.6]] as const) {
      light.position.set(x, y, z).multiplyScalar(radius).applyQuaternion(turn).add(center);
      light.target.position.copy(center);
    }
    const { camera } = this.key.shadow;
    Object.assign(camera, { left: -2 * radius, right: 2 * radius, top: 2 * radius, bottom: -2 * radius, near: radius, far: 10 * radius });
    camera.updateProjectionMatrix();
    this.key.shadow.normalBias = 0.01 * radius;
  }

  private clear() {
    for (const mesh of this.parts.children as Array<THREE.Mesh<THREE.BufferGeometry, THREE.Material>>) { mesh.geometry.dispose(); mesh.material.dispose(); }
    this.parts.clear();
  }

  dispose() {
    cancelAnimationFrame(this.pending);
    this.resizer.disconnect();
    this.controls.dispose();
    this.clear();
    this.bed.geometry.dispose();
    this.bed.material.dispose();
    this.map.dispose();
    this.scene.environment?.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }
}
