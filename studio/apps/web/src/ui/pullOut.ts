// Pulling something off the shelf: its picture hangs on the pointer until the workplane is reached, and there the thing itself
// follows, on the grid, or standing on the side of a part that is under it and turned to it. Letting go sets it down.

import * as THREE from "three";
import { footOn, type Loose } from "@/doc/loose";
import type { Body, Entry, MeshData, Transform } from "@/doc/types";
import { Hole, type HolePreset } from "@/tools/Hole";
import { distances } from "@/tools/OnFace";
import { BodyView, transformOf } from "@/view/BodyView";
import type { Dim } from "@/view/Dims";
import { pick } from "@/view/picking";
import { axes, flat, snapped } from "@/view/plane";
import { prefs } from "./prefs";
import { studio } from "./studio";
import { view } from "./Viewport";

type Place = { transform: Transform; dims: Dim[] };
const clean = (value: number) => Math.round(value * 1e6) / 1e6;
/** Where a thing goes whose own box is `box`, with the pointer here. Null beside the 3D view. */
function under(x: number, y: number, box: THREE.Box3, hole: boolean, free = false): Place | null {
  const { stage } = studio, room = stage?.renderer.domElement.getBoundingClientRect();
  if (!stage || !room || x < room.left || x > room.right || y < room.top || y > room.bottom) return null;
  const hit = pick(stage, studio.views.values(), x, y, { edges: false }), at = new THREE.Vector3(), middle = box.getCenter(new THREE.Vector3()), high = box.max.z - box.min.z;
  const { snap, grid } = prefs.get(), { ground } = studio, back = ground.clone().invert(), up = hit?.normal.clone().transformDirection(hit.view.group.matrix).transformDirection(back);
  if (hit && up && up.z < 0.999) { // a side that does not look the way the workplane does
    const { matrix } = hit.view.group, face = hit.face ? flat(hit.view, hit.face) : null, touch = hit.point.clone().applyMatrix4(matrix.clone().invert());
    const spot = face && !free ? snapped(face, touch, snap ? grid : 0, 9 * stage.pixelSize(hit.point)) : touch, normal = face?.normal ?? hit.normal;
    const [u, w] = axes(normal), basis = new THREE.Matrix4().makeBasis(u, w, normal).setPosition(spot);
    // Its foot is on the side. A hole reaches a millimetre out of it.
    basis.multiply(new THREE.Matrix4().makeTranslation(-middle.x, -middle.y, (hole ? 1 - high : 0) - box.min.z));
    return { transform: transformOf(matrix.clone().multiply(basis)), dims: face ? distances(face, spot) : [] };
  }
  const level = hit && up;
  if (level) at.copy(hit.point);
  else if (!stage.ray(x, y).ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 0, 1), 0).applyMatrix4(ground), at)) return null;
  at.applyMatrix4(back);
  const step = snap && grid > 0 && !free ? grid : 0.01, on = (value: number) => Math.round(value / step) * step;
  const pos: Transform["pos"] = [clean(on(at.x) - middle.x), clean(on(at.y) - middle.y), clean(footOn(level ? at.z : 0, high, hole, studio.ui.get().plane !== null) - box.min.z)], top = level && hit.face ? flat(hit.view, hit.face) : null;
  return { transform: transformOf(ground.clone().multiply(new THREE.Matrix4().makeTranslation(...pos))), dims: top ? distances(top, new THREE.Vector3(on(at.x), on(at.y), at.z).applyMatrix4(ground).applyMatrix4(hit!.view.group.matrix.clone().invert())) : [] };
}

type Press = { clientX: number; clientY: number; pointerId: number; currentTarget: EventTarget & HTMLElement };
/** Follows the pointer from a press on a tile: `begin` once it really pulls, then `follow`, and `drop` or `end`. */
function pulled(press: Press, act: { begin: () => void; follow: (at: PointerEvent, held: boolean) => boolean; drop: (at: PointerEvent, over: boolean) => void; end: () => void }) {
  const { stage } = studio, tile = press.currentTarget;
  if (!stage) return;
  const stop = new AbortController();
  let hand: HTMLElement | null = null;
  const end = () => {
    stop.abort();
    hand?.remove();
    view.current?.dims.set([]);
    act.end();
    stage.controls.enabled = true;
    stage.invalidate();
  };
  const listen = <K extends "pointermove" | "pointerup" | "pointercancel" | "keydown">(type: K, run: (event: WindowEventMap[K]) => void) => window.addEventListener(type, run, { signal: stop.signal, capture: true });
  const follow = (event: PointerEvent) => {
    if (!hand) return;
    hand.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`;
    hand.hidden = act.follow(event, true);
    stage.invalidate();
  };
  listen("pointermove", (event) => {
    if (event.pointerId !== press.pointerId) return;
    if (!hand && Math.hypot(event.clientX - press.clientX, event.clientY - press.clientY) > 6) {
      hand = document.createElement("div");
      hand.className = "in-hand";
      hand.append(tile.querySelector("img, .no-picture")!.cloneNode(true));
      document.body.append(hand);
      act.begin();
    }
    follow(event);
  });
  listen("pointerup", (event) => {
    if (event.pointerId !== press.pointerId) return;
    follow(event);
    const room = stage.renderer.domElement.getBoundingClientRect(), held = hand !== null;
    if (held) act.drop(event, event.clientX >= room.left && event.clientX <= room.right && event.clientY >= room.top && event.clientY <= room.bottom);
    end();
  });
  listen("pointercancel", end);
  listen("keydown", (event) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); end(); } });
}

export function pullOut(press: Press, what: Loose, begun: () => void) {
  const { stage, session } = studio, stop = new AbortController();
  if (!stage || !session) return;
  let now: PointerEvent | null = null, made: { entry: Entry; mesh: MeshData; box: THREE.Box3 } | null = null, shape: BodyView | null = null, place: Place | null = null;
  const follow = () => {
    place = made && now && under(now.clientX, now.clientY, made.box, what.hole, now.altKey);
    if (place && made) {
      const body: Body = { id: "pulled", name: what.label, color: "#04d9c4", visible: true, locked: false, transform: place.transform, kind: "features", ...(what.hole && { hole: true }) };
      if (!shape) { shape = new BodyView(body.id); stage.helpers.add(shape.group); }
      shape.update(body, made.entry, made.mesh, studio.edgeColor);
    }
    if (shape) shape.group.visible = place !== null;
    view.current?.dims.set(place?.dims ?? []);
    return place !== null;
  };
  pulled(press, {
    begin: () => {
      begun();
      studio.closeTool();
      studio.select([]);
      void session.preview(what.op(), stop.signal).then(({ reply, meshes }) => {
        const [entry] = reply.bodies, mesh = entry && meshes.get(entry.id);
        if (mesh && !stop.signal.aborted) { made = { entry, mesh, box: new THREE.Box3(new THREE.Vector3(...entry.measured.bbox_min), new THREE.Vector3(...entry.measured.bbox_max)) }; follow(); stage.invalidate(); }
      }).catch((error) => { if (!stop.signal.aborted) studio.fail(error); });
    },
    follow: (at) => { now = at; return follow(); },
    drop: (at, over) => {
      if (place) void studio.putDown(what, place.transform);
      else if (over) void studio.putDown(what, (box) => under(at.clientX, at.clientY, box, what.hole, at.altKey)?.transform ?? null); // let go before its shape was there
    },
    end: () => { stop.abort(); shape?.dispose(); },
  });
}

/** A hole off the shelf: the Hole tool takes it over a part, and letting go cuts it. */
export function pullHole(press: Press, preset: HolePreset, begun: () => void) {
  let tool: Hole | null = null, there = false;
  pulled(press, {
    begin: () => { begun(); tool = new Hole(null, preset); studio.openTool(tool); tool.setPicks([]); },
    follow: (at) => { there = tool?.carry(at.clientX, at.clientY, at.altKey) ?? false; return there; },
    drop: (_, over) => { if (there) void tool!.ok(); else { studio.closeTool(); if (over) studio.setNudge("Pull it onto a flat side of a part"); } tool = null; },
    end: () => { if (tool) studio.closeTool(); },
  });
}
