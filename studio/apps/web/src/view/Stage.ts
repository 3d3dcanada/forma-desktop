// The 3D view: renderer, camera, light, workplane and the frame loop. A frame is drawn only after invalidate(),
// so a window nobody touches draws nothing. Z is up, as in the document.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { ViewportGizmo } from "three-viewport-gizmo";
import { small } from "@/ui/small";

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);

export type StageColors = { background: string; grid: string; gridMajor: string; text: string; cube: string; cubeHover: string; accent: string };
type ViewName = "home" | "top" | "bottom" | "front" | "back" | "left" | "right";

const HOME = new THREE.Vector3(0.62, -0.78, 0.55).normalize();
const VIEWS: Record<ViewName, THREE.Vector3> = {
  home: HOME,
  top: new THREE.Vector3(0, -0.0001, 1),
  bottom: new THREE.Vector3(0, -0.0001, -1),
  front: new THREE.Vector3(0, -1, 0),
  back: new THREE.Vector3(0, 1, 0),
  left: new THREE.Vector3(-1, 0, 0),
  right: new THREE.Vector3(1, 0, 0),
};
/** How much of the view a framed body fills along its tighter direction. */
const FRAME_FILL = 0.55;
const PICTURE_WIDTH = 320;
const FOV = 32;

/** What is right and what is up for an eye that looks from `direction`. */
function across(direction: THREE.Vector3, above = new THREE.Vector3(0, 0, 1)) {
  const right = new THREE.Vector3().crossVectors(above, direction);
  if (right.lengthSq() < 1e-8) right.set(1, 0, 0);
  right.normalize();
  return [right, new THREE.Vector3().crossVectors(direction, right)];
}

export class Stage {
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(FOV, 1, 0.5, 20000);
  readonly renderer: THREE.WebGLRenderer;
  readonly controls: OrbitControls;
  /** Bodies and nothing else: what a project picture shows. */
  readonly bodies = new THREE.Group();
  /** Handles, highlights and dimension lines. */
  readonly helpers = new THREE.Group();
  /** HTML labels, placed over the canvas by whoever owns them. */
  readonly labels: HTMLDivElement;
  readonly frameTimes: number[] = [];
  /** Room for what is still being made. The view leaves space for it. */
  room = new THREE.Box3();
  frames = 0;
  private gizmo: ViewportGizmo | null = null;
  private ground = new THREE.Group();
  private pending = 0;
  private beforeDraw = new Set<() => void>();
  private afterDraw = new Set<() => void>();
  private resizer: ResizeObserver;
  private flight: { from: THREE.Vector3; to: THREE.Vector3; targetFrom: THREE.Vector3; targetTo: THREE.Vector3; start: number; ms: number } | null = null;
  private colors: StageColors | null = null;
  private groundSize = 0;
  private aside = false; // the workplane lies on a side of a part
  private lastDraw = 0;
  private wide = 0;
  private tall = 0;
  private nearer = 1;
  /** How much of the right side a panel lies over. The part stands in the middle of the rest. */
  inset = 0;
  private cold: THREE.Scene | null = null;
  private dead = false;

  constructor(readonly host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance", stencil: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.localClippingEnabled = true;
    this.renderer.domElement.setAttribute("aria-hidden", "true");
    host.appendChild(this.renderer.domElement);
    this.labels = document.createElement("div");
    this.labels.className = "stage-labels";
    host.appendChild(this.labels);

    this.camera.position.copy(HOME).multiplyScalar(260);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false;
    this.controls.zoomToCursor = true;
    this.controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
    this.controls.addEventListener("change", this.invalidate);
    this.controls.addEventListener("start", () => { this.flight = null; });
    // The wheel over a label means the model behind it. Without this the labels would swallow it.
    this.labels.addEventListener("wheel", (event) => { event.preventDefault(); this.renderer.domElement.dispatchEvent(new WheelEvent("wheel", event)); }, { passive: false });

    const sky = new THREE.HemisphereLight(0xffffff, 0x8d93a0, 1.55);
    sky.position.set(0, 0, 1);
    const key = new THREE.DirectionalLight(0xffffff, 1.9);
    key.position.set(0.35, 0.5, 1); // held by the camera, so a face looking at you is never black
    this.camera.add(key);
    this.ground.matrixAutoUpdate = false;
    this.scene.add(sky, this.camera, this.ground, this.bodies, this.helpers);

    this.resizer = new ResizeObserver(() => this.resize());
    this.resizer.observe(host);
    this.resize();
  }

  dispose() {
    this.dead = true;
    cancelAnimationFrame(this.pending);
    this.resizer.disconnect();
    this.controls.dispose();
    this.gizmo?.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
    this.labels.remove();
  }

  /** Runs before each drawn frame, for labels that follow the model. Returns a function that stops it. */
  onFrame(run: () => void) {
    this.beforeDraw.add(run);
    return () => { this.beforeDraw.delete(run); };
  }

  /** Runs right after a frame was drawn, while its picture can still be copied. */
  onDrawn(run: () => void) {
    this.afterDraw.add(run);
    return () => { this.afterDraw.delete(run); };
  }

  invalidate = () => {
    if (this.pending || this.dead) return;
    this.pending = requestAnimationFrame(this.draw);
  };

  /**
   * Draw what is hidden now once, so that the first click does not wait for the graphics card to get ready for it.
   * It has to go to the real canvas: a card prepares anew for every kind of target.
   */
  async warm(...samples: THREE.Object3D[]) {
    const scene = new THREE.Scene().add(...samples);
    const compiled: Array<Promise<unknown>> = [];
    this.withHidden(() => compiled.push(this.renderer.compileAsync(this.scene, this.camera), this.renderer.compileAsync(scene, this.camera, this.scene)));
    await Promise.all(compiled).catch(() => {});
    if (this.dead) return;
    this.cold = scene;
    this.invalidate();
  }

  /** Run with every helper on show: hidden ones, ones outside the view, and ones that have no points yet. */
  private withHidden(run: () => void) {
    const undo: Array<() => void> = [], filler = new THREE.BufferGeometry();
    for (const name of ["position", "normal", "color"]) filler.setAttribute(name, new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1], 3));
    this.helpers.traverse((object) => {
      const { visible, frustumCulled } = object, drawn = object as THREE.Mesh, { geometry } = drawn;
      object.visible = true;
      object.frustumCulled = false;
      if (geometry && !geometry.getAttribute("position")) drawn.geometry = filler;
      undo.push(() => { object.visible = visible; object.frustumCulled = frustumCulled; if (geometry) drawn.geometry = geometry; });
    });
    run();
    undo.forEach((put) => put());
    filler.dispose();
  }

  private draw = (now: number) => {
    this.pending = 0;
    const flying = this.fly(now);
    this.camera.updateMatrixWorld();
    this.beforeDraw.forEach((run) => run());
    if (this.fine) this.fine.lines.visible = this.fine.step / this.pixelSize(this.controls.target) > 12;
    if (this.cold) { // the picture below is drawn over this one before anybody sees it
      this.withHidden(() => { this.renderer.render(this.scene, this.camera); this.renderer.render(this.cold!, this.camera); });
      this.cold = null;
    }
    this.renderer.render(this.scene, this.camera);
    this.afterDraw.forEach((run) => run());
    this.gizmo?.render();
    this.frames += 1;
    if (now - this.lastDraw < 250) {
      this.frameTimes.push(now - this.lastDraw);
      if (this.frameTimes.length > 600) this.frameTimes.shift();
    }
    this.lastDraw = now;
    if (flying || this.gizmo?.animating) this.invalidate();
  };

  private resize() {
    const width = Math.max(1, this.host.clientWidth);
    const height = Math.max(1, this.host.clientHeight);
    if (small.get().on && this.tall && width === this.wide && height !== this.tall) this.keepSize(height / this.tall);
    const was = this.wide * this.tall;
    [this.wide, this.tall] = [width, height];
    this.inset = parseFloat(getComputedStyle(this.host).getPropertyValue("--inset")) || 0;
    this.camera.aspect = width / height;
    if (this.inset) this.camera.setViewOffset(width, height, this.inset / 2, 0, width, height); else this.camera.clearViewOffset();
    this.camera.updateProjectionMatrix();
    this.keepPlace(width * height > was);
    this.renderer.setSize(width, height);
    this.gizmo?.update();
    // Setting the size clears the canvas. Drawing in the same turn keeps it from flashing.
    if (this.pending) cancelAnimationFrame(this.pending);
    this.draw(performance.now());
  }

  /** A panel that comes up on a phone takes height from the view. The part keeps its size there, as far as it fits, and
   *  the eye goes back when the panel closes. */
  private keepSize(ratio: number) {
    const { position } = this.camera, { target } = this.controls, off = position.clone().sub(target);
    const least = ratio < 1 ? Math.min(1, this.fit(this.contentBox(), off.clone().normalize(), FRAME_FILL) / off.length()) : 0;
    const by = ratio < 1 ? Math.max(ratio, least) : Math.min(ratio, 1 / this.nearer);
    this.nearer *= by;
    position.copy(target).addScaledVector(off, by);
    if (this.flight) for (const [at, to] of [[this.flight.from, this.flight.targetFrom], [this.flight.to, this.flight.targetTo]]) at.sub(to).multiplyScalar(by).add(to);
  }

  /** On a phone: a place that was touched stays under the finger when a panel takes room from the view, as far as it is still in sight. */
  touched: { at: THREE.Vector3; x: number; y: number; /** The ends of its handles, which have to be in sight. */ ends: () => Array<{ x: number; y: number }> } | null = null;
  private shifted = new THREE.Vector3();
  keepPlace(larger = false) {
    const { camera, controls: { target }, touched } = this;
    const move = (by: THREE.Vector3) => { this.shifted.add(by); for (const at of [camera.position, target]) at.add(by); camera.updateMatrixWorld(); };
    if (touched) {
      camera.updateMatrixWorld();
      const now = this.project(touched.at), size = this.pixelSize(touched.at), [right, up] = [new THREE.Vector3(), new THREE.Vector3()], clamp = THREE.MathUtils.clamp;
      camera.matrixWorld.extractBasis(right, up, new THREE.Vector3());
      // Room for the handle and its number over it, and for the handle beside it. On its side the cube stands there too.
      const cube = this.wide > this.tall ? 120 : 0, x = clamp(touched.x, 70, Math.max(70, this.wide - 70 - cube)), y = clamp(touched.y, Math.min(230, this.tall * 0.62), Math.max(this.tall * 0.62, this.tall - 50));
      move(right.clone().multiplyScalar((now.x - x) * size).addScaledVector(up, (y - now.y) * size));
      const ends = touched.ends(), over = (key: "x" | "y", low: number, high: number) => { const all = ends.map((end) => end[key]), least = Math.min(...all), most = Math.max(...all); return least < low ? least - low : most > high ? Math.min(most - high, least - low) : 0; };
      if (ends.length) move(right.multiplyScalar(over("x", 24, this.wide - 24 - cube) * size).addScaledVector(up, -over("y", 90, this.tall - 24) * size));
      this.touched = null;
    } else if (larger) move(this.shifted.clone().negate()); // the panel is gone, and the view is where it was
    this.invalidate();
  }

  setColors(colors: StageColors) {
    this.colors = colors;
    this.scene.background = new THREE.Color(colors.background);
    this.groundSize = 0;
    this.layGround();
    this.gizmo?.dispose();
    const face = { color: colors.cube, labelColor: colors.text, hover: { color: colors.cubeHover, labelColor: "#ffffff" } };
    const bevel = { color: colors.cube, opacity: 1, hover: { color: colors.cubeHover, opacity: 1 } };
    // The library's front is the +Y side. Here, as on a drawing, the front is the side at -Y.
    this.gizmo = new ViewportGizmo(this.camera, this.renderer, {
      container: this.host, type: "cube", size: 96, placement: "top-right", offset: { top: small.get().on ? 70 : 8, right: 8 }, className: "view-cube", animated: true, speed: 1.6, resolution: 128,
      font: { family: "Geist Variable, Geist, system-ui, sans-serif", weight: 600 }, background: { enabled: true, color: colors.cube, hover: { color: colors.cube } }, corners: bevel, edges: bevel,
      right: face, left: face, top: face, bottom: face, front: { ...face, label: "Back" }, back: { ...face, label: "Front" },
    });
    // The package leaves cracks between its faces, edges and corners in a Z-up world. A solid core of the same colour closes them.
    const core = new THREE.Mesh(new RoundedBoxGeometry(1.96, 1.96, 1.96, 5, 0.18), new THREE.MeshBasicMaterial({ color: colors.cube })); // its faces are at 1 and -1
    core.raycast = () => {};
    // It also writes the names of the top and the bottom sideways.
    this.gizmo.traverse((part) => { if (Math.abs(part.position.z) > 0.5 && Math.hypot(part.position.x, part.position.y) < 1e-3) part.rotateZ(-Math.PI / 2); });
    this.gizmo.add(core);
    this.gizmo.attachControls(this.controls);
    this.gizmo.addEventListener("change", this.invalidate);
    this.invalidate();
  }

  /** Put the workplane there: on the ground, or on a side of a part. */
  lay(place: THREE.Matrix4) {
    const aside = !place.equals(new THREE.Matrix4());
    if (aside !== this.aside) this.groundSize = 0;
    this.aside = aside;
    this.ground.matrix.copy(place);
    this.ground.matrixWorldNeedsUpdate = true;
    this.layGround();
    this.invalidate();
  }

  /** Single millimetres between the fives, for as long as they are wide enough to tell apart. */
  private fine: { lines: THREE.LineSegments; step: number } | null = null;
  /** The workplane is 100 mm to start with and grows with what stands on it. */
  layGround() {
    if (!this.colors) return;
    const box = this.contentBox().applyMatrix4(this.ground.matrix.clone().invert());
    const reach = box.isEmpty() ? 50 : Math.max(50, ...[box.min.x, box.min.y, box.max.x, box.max.y].map(Math.abs));
    const step = 10 ** Math.max(0, Math.ceil(Math.log10(reach / 100)));
    const size = Math.ceil((reach * 1.5) / (step * 50)) * step * 50;
    if (size === this.groundSize) return;
    this.groundSize = size;
    this.ground.traverse((object) => { if (object instanceof THREE.LineSegments) { object.geometry.dispose(); (object.material as THREE.Material).dispose(); } });
    this.ground.clear();
    const lines = (every: number, skip: number, color: string, opacity: number) => {
      const points: number[] = [];
      for (let at = -size; at <= size + 1e-6; at += every) {
        if (skip && Math.abs(at / skip - Math.round(at / skip)) < 1e-6) continue;
        if (Math.abs(at) < 1e-6) continue;
        points.push(at, -size, 0, at, size, 0, -size, at, 0, size, at, 0);
      }
      return this.line(points, color, opacity);
    };
    this.fine = { lines: lines(step, step * 5, this.colors.grid, 0.5), step };
    this.ground.add(this.fine.lines, lines(step * 5, step * 50, this.colors.grid, 1), lines(step * 50, 0, this.colors.gridMajor, 1));
    this.ground.add(this.line([-size, 0, 0, size, 0, 0], "#c8504a", 0.9), this.line([0, -size, 0, 0, size, 0], "#4f9d57", 0.9));
  }

  private line(points: number[], color: string, opacity: number) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    // Drawn first and without depth, so the bottom edges of a body standing on it stay clean. On a side it lies over the side.
    const line = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: new THREE.Color(this.colors?.background).lerp(new THREE.Color(color), opacity), depthWrite: false }));
    line.renderOrder = this.aside ? 1 : -1;
    return line;
  }

  contentBox() {
    return this.bodyBox().union(this.room);
  }
  private bodyBox() {
    const box = new THREE.Box3();
    for (const body of this.bodies.children) if (body.visible) box.expandByObject(body);
    return box;
  }

  // ---- camera ----

  /** Where a point lands on the canvas, in CSS pixels. `behind` is true when it is behind the camera. */
  project(point: THREE.Vector3) {
    const at = point.clone().project(this.camera);
    return { x: ((at.x + 1) / 2) * this.host.clientWidth, y: ((1 - at.y) / 2) * this.host.clientHeight, behind: at.z > 1 };
  }

  ray(clientX: number, clientY: number) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const caster = new THREE.Raycaster();
    caster.setFromCamera(new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, 1 - ((clientY - rect.top) / rect.height) * 2), this.camera);
    return caster;
  }

  /** Millimetres that one CSS pixel covers at a point. */
  pixelSize(at: THREE.Vector3) {
    const depth = Math.max(0.01, at.clone().sub(this.camera.position).dot(this.camera.getWorldDirection(new THREE.Vector3())));
    return (2 * depth * Math.tan((this.camera.fov * Math.PI) / 360)) / this.host.clientHeight;
  }

  inView(box: THREE.Box3) {
    if (box.isEmpty()) return true;
    const right = 0.96 - (2 * this.inset) / this.host.clientWidth;
    return corners(box).every((corner) => {
      const at = corner.project(this.camera);
      return at.x > -0.96 && at.x < right && Math.abs(at.y) < 0.96 && at.z < 1;
    });
  }

  /** From how far a box fills `fill` of the tighter direction. */
  private fit(box: THREE.Box3, direction: THREE.Vector3, fill: number, above?: THREE.Vector3) {
    if (box.isEmpty()) return 1;
    const centre = box.getCenter(new THREE.Vector3()), [right, up] = across(direction, above);
    const tanV = Math.tan((this.camera.fov * Math.PI) / 360) * fill, tanH = tanV * ((this.host.clientWidth - this.inset) / Math.max(1, this.host.clientHeight));
    return Math.max(1, ...corners(box).map((corner) => { corner.sub(centre); return Math.max(Math.abs(corner.dot(right)) / tanH, Math.abs(corner.dot(up)) / tanV) + corner.dot(direction); }));
  }

  /** Put a box in the middle of the canvas so that it fills `fill` of the tighter direction. */
  frame(box: THREE.Box3, options: { direction?: THREE.Vector3; up?: THREE.Vector3; fill?: number; animate?: boolean } = {}) {
    if (box.isEmpty()) box = new THREE.Box3(new THREE.Vector3(-40, -40, 0), new THREE.Vector3(40, 40, 20));
    const direction = (options.direction ?? this.camera.position.clone().sub(this.controls.target)).clone().normalize();
    const centre = box.getCenter(new THREE.Vector3()), [right, up] = across(direction, options.up), distance = this.fit(box, direction, options.fill ?? FRAME_FILL, options.up);
    // The near side of a deep box looks bigger, so its middle is not the middle of the picture. Aim at that instead.
    const eye = distance;
    const middle = (axis: THREE.Vector3) => { const seen = corners(box).map((corner) => { corner.sub(centre); return corner.dot(axis) / (eye - corner.dot(direction)); }); return ((Math.min(...seen) + Math.max(...seen)) / 2) * eye; };
    const aim = centre.clone().addScaledVector(right, middle(right)).addScaledVector(up, middle(up));
    this.moveCamera(aim.clone().addScaledVector(direction, distance), aim, options.animate ?? true);
  }

  /** The rectangle a box takes on the canvas, in its pixels. */
  boundsOnScreen(box: THREE.Box3) {
    const out = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
    for (let i = 0; i < 8; i += 1) {
      const { x, y } = this.project(new THREE.Vector3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z));
      out.left = Math.min(out.left, x); out.right = Math.max(out.right, x); out.top = Math.min(out.top, y); out.bottom = Math.max(out.bottom, y);
    }
    return out;
  }

  view(name: ViewName, animate = true) {
    this.frame(this.contentBox(), { direction: VIEWS[name], animate });
  }

  zoom(factor: number) {
    const target = this.controls.target;
    this.moveCamera(target.clone().add(this.camera.position.clone().sub(target).multiplyScalar(factor)), target.clone(), true);
  }

  moveCamera(position: THREE.Vector3, target: THREE.Vector3, animate: boolean) {
    const still = !animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.flight = { from: this.camera.position.clone(), to: position, targetFrom: this.controls.target.clone(), targetTo: target, start: performance.now(), ms: still ? 0 : 220 };
    if (still) this.fly(performance.now());
    this.invalidate();
  }

  private fly(now: number) {
    if (!this.flight) return false;
    const { from, to, targetFrom, targetTo, start, ms } = this.flight;
    const t = ms ? Math.min(1, Math.max(0, now - start) / ms) : 1;
    const ease = t * t * (3 - 2 * t);
    this.controls.target.lerpVectors(targetFrom, targetTo, ease);
    // Turn around the target instead of cutting through the part.
    const a = from.clone().sub(targetFrom), b = to.clone().sub(targetTo);
    const turn = new THREE.Quaternion().setFromUnitVectors(a.clone().normalize(), b.clone().normalize());
    const offset = a.applyQuaternion(new THREE.Quaternion().slerp(turn, ease)).setLength(THREE.MathUtils.lerp(from.distanceTo(targetFrom), b.length(), ease));
    this.camera.position.copy(this.controls.target).add(offset);
    this.camera.lookAt(this.controls.target);
    this.controls.update();
    if (t < 1) return true;
    this.flight = null;
    return false;
  }

  get flying() {
    return this.flight !== null;
  }

  // ---- picture ----

  /** Paints over a picture what is no part of the scene. */
  overPicture: ((paper: CanvasRenderingContext2D, camera: THREE.Camera) => void) | null = null;

  /** A small picture of the bodies, drawn off screen and fetched when the graphics card is done with it. */
  async picture(width = PICTURE_WIDTH): Promise<string> {
    const height = Math.round((width * 3) / 4);
    const camera = new THREE.PerspectiveCamera(FOV, width / height, this.camera.near, this.camera.far);
    const box = this.bodyBox(), size = box.getSize(new THREE.Vector3()).length() || 100, centre = box.isEmpty() ? new THREE.Vector3() : box.getCenter(new THREE.Vector3());
    camera.position.copy(centre).addScaledVector(HOME, size / 2 / Math.sin((camera.fov * Math.PI) / 360));
    camera.lookAt(centre);
    camera.updateMatrixWorld();
    const laid = this.ground.matrix.clone();
    this.lay(new THREE.Matrix4());
    this.helpers.visible = false;
    const shot = this.shoot(this.scene, camera, width, height);
    this.helpers.visible = true;
    this.lay(laid);
    const canvas = await shot;
    this.overPicture?.(canvas.getContext("2d") as CanvasRenderingContext2D, camera);
    return canvas.toDataURL("image/png").split(",")[1] ?? "";
  }

  /** Gets the card ready to `shoot` a scene, without holding up the window. */
  prepare(scene: THREE.Scene, camera: THREE.Camera) {
    const target = new THREE.WebGLRenderTarget(1, 1, { samples: 4, colorSpace: THREE.SRGBColorSpace });
    this.renderer.setRenderTarget(target);
    const ready = this.renderer.compileAsync(scene, camera);
    this.renderer.setRenderTarget(null);
    return ready.finally(() => target.dispose());
  }

  /** Any scene, drawn off screen at once and fetched when the graphics card is done with it. A second renderer takes a third of a second to begin. */
  async shoot(scene: THREE.Scene, camera: THREE.Camera, width: number, height: number): Promise<HTMLCanvasElement> {
    const target = new THREE.WebGLRenderTarget(width, height, { samples: 4, colorSpace: THREE.SRGBColorSpace }), pixels = new Uint8Array(width * height * 4);
    const ground = this.renderer.getClearColor(new THREE.Color()), solid = this.renderer.getClearAlpha();
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.setRenderTarget(target);
    this.renderer.render(scene, camera);
    this.renderer.setRenderTarget(null);
    this.renderer.setClearColor(ground, solid);
    await this.renderer.readRenderTargetPixelsAsync(target, 0, 0, width, height, pixels);
    target.dispose();
    // The soft pixels at a rim over nothing come mixed with black.
    for (let i = 0; i < pixels.length; i += 4) { const seen = pixels[i + 3]; if (seen > 0 && seen < 255) for (let k = i; k < i + 3; k += 1) pixels[k] = Math.min(255, (pixels[k] * 255) / seen); }
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    // In plain memory. On the graphics card, reading it back waits for every frame that is still to be drawn: seconds on a slow one.
    const context = canvas.getContext("2d", { willReadFrequently: true }) as CanvasRenderingContext2D;
    const image = context.createImageData(width, height);
    for (let row = 0; row < height; row += 1) image.data.set(pixels.subarray((height - 1 - row) * width * 4, (height - row) * width * 4), row * width * 4);
    context.putImageData(image, 0, 0);
    return canvas;
  }
}

export function corners(box: THREE.Box3) {
  const { min, max } = box;
  return [min.x, max.x].flatMap((x) => [min.y, max.y].flatMap((y) => [min.z, max.z].map((z) => new THREE.Vector3(x, y, z))));
}
