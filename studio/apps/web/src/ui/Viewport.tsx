"use client";

// Joins the 3D view to the studio: builds the stage once, puts the handles and sizes on what is selected, and gives
// the pointer its everyday meaning when no command is open.

import { useEffect, useRef } from "react";
import { Vector3 } from "three";
import type { Vec3 } from "@/doc/types";
import { Arrow, type Pull } from "@/view/Arrow";
import { samples } from "@/view/BodyView";
import { Dims, type Dim } from "@/view/Dims";
import { Flags } from "@/view/Flags";
import { Ghosts } from "@/view/Ghosts";
import { Lens } from "@/view/Lens";
import { Marks } from "@/view/Marks";
import { Mover } from "@/view/Mover";
import { Pointer, type PointerMode } from "@/view/Pointer";
import { Resizer } from "@/view/Resizer";
import { Note } from "@/tools/Note";
import { Notes, type NoteMark } from "@/view/Notes";
import { RulerMark } from "@/view/RulerMark";
import { Section } from "@/view/Section";
import { Sheet } from "@/view/Sheet";
import { Stage, type StageColors } from "@/view/Stage";
import { warmThumb } from "@/view/thumb";
import { bodyDims, roundDims, stepDims } from "./partDims";
import { bodyMenu, viewMenu } from "./menus";
import { prefs } from "./prefs";
import { chat } from "./chat";
import { besides, grip, gripOf } from "./grip";
import { checks } from "./checks";
import { scanned } from "./scan";
import { small } from "./small";
import { EdgeTool } from "@/tools/edges";
import { planeOf } from "@/tools/Section";
import { rulerDims, rulerFrame } from "./ruler";
import { studio, type Pick } from "./studio";
import { taking } from "./takes";
import { formatLength, parseLength, parseNumber } from "./units";

const BESIDE = 48; // CSS pixels from a finger to the handle it brought
export type Hands = { stage: Stage; pointer: Pointer; mover: Mover; dims: Dims; resizer: Resizer; arrow: Arrow };
/** The live view, for commands and tests. Null while no project is open. */
export const view: { current: Hands | null } = { current: null };

function stageColors(): StageColors {
  const css = getComputedStyle(document.documentElement), read = (name: string) => css.getPropertyValue(name).trim();
  return { background: read("--stage"), grid: read("--stage-grid"), gridMajor: read("--stage-grid-major"), text: read("--text"), cube: read("--cube"), cubeHover: read("--accent"), accent: read("--accent") };
}

export function Viewport() {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!host.current) return;
    const stage = new Stage(host.current);
    const dims = new Dims(stage), pointer = new Pointer(stage, () => studio.views.values());
    let live: Vec3 | null = null;

    const mover = new Mover(stage, {
      snapping: () => ({ on: prefs.get().snap, grid: prefs.get().grid }),
      others: () => [...studio.views.values()],
      ground: () => studio.ground,
      parse: parseLength,
      parseAngle: parseNumber,
      format: (mm) => formatLength(mm),
      pulling: (kind) => {
        resizer.hidden = kind !== null;
        showDims();
        studio.ui.set({ pulling: kind });
      },
      commit: (moved, label) => {
        void (moved.length === 1
          ? studio.op({ op: "body.update", body: moved[0].id, args: { transform: moved[0].transform }, label })
          : studio.op({ op: "batch", args: { ops: moved.map(({ id, transform }) => ({ op: "body.update", body: id, args: { transform } })) }, label }));
      },
    });
    const resizer = new Resizer(stage, {
      grid: () => (prefs.get().snap ? prefs.get().grid : 0),
      arrows: () => mover.arrows,
      hold: (held) => { mover.idle = held; },
      show: (size) => { live = size; showDims(); },
      commit: (body, args) => void studio.updateFeature(body, args.id, args, `Resized ${studio.session?.body(body)?.name ?? "the shape"}`),
    });
    const marks = new Marks(stage), sheet = new Sheet(stage), section = new Section(stage), flags = new Flags(stage), lens = new Lens(stage), measure = new RulerMark(stage), notes = new Notes(stage);
    const arrow = new Arrow(stage, () => (prefs.get().snap ? prefs.get().grid : 0));
    pointer.handled = (event) => arrow.over(event) || (!mover.dragging && (event.type === "pointerdown" ? resizer.grab(event) : resizer.hover(event.clientX, event.clientY))) || mover.busy;
    pointer.taken = () => mover.dragging !== null;
    dims.keepClear = () => mover.place;

    const showNotes = () => {
      const { tool } = studio.ui.get(), writes = tool instanceof Note ? tool : null, still = studio.session?.snapshot.past !== null || Boolean(tool && !writes);
      const marks = tool?.id === "sketch" ? [] : [...studio.views.values()].flatMap((view) => (studio.session?.body(view.id)?.notes ?? []).flatMap((note, at): NoteMark[] => (writes?.hidesNote(view.id, at) ? [] : [{ key: `${view.id}/${at}`, view, note, press: still ? undefined : () => studio.openTool(new Note({ body: view.id, at })) }])));
      notes.set([...marks, ...(writes?.drafted ? [writes.drafted] : [])]);
    };
    const showDims = () => {
      const { ruler, tool } = studio.ui.get();
      dims.set([...sizes(), ...(ruler && !tool && mover.dragging !== "turn" ? rulerDims().map((dim) => (mover.dragging ? { ...dim, set: undefined } : dim)) : [])]);
    };
    const sizes = (): Dim[] => {
      const { selection, tool, step } = studio.ui.get(), only = selection.length === 1 && selection[0].kind === "body" ? studio.views.get(selection[0].body) : undefined;
      if (tool && !mover.dragging) return tool.dims();
      if (mover.dragging || !selection.length || new Set(selection.map((pick) => pick.body)).size > 1) return [];
      const own = studio.views.get(selection[0].body), body = own && studio.session?.body(own.id), eye = stage.camera.position, [pick] = selection;
      if (!own || !body) return [];
      if (only) {
        const feature = step && !live ? studio.feature(only.id, step) : undefined;
        return feature && body.features?.length !== 1 ? stepDims(only, body, feature, eye) : bodyDims(only, eye, live ?? undefined);
      }
      const part = selection.length === 1 ? (pick.kind === "face" ? own.face(pick.id) : pick.kind === "edge" ? own.edge(pick.id) : undefined) : undefined;
      return part ? roundDims(own, body, part, eye) : [];
    };

    // On a phone the handle of what was touched stands beside the finger's place, so that nothing of it lies under the hand.
    let touched: { pick: Pick; at: Vector3; side: number } | null = null;
    const besideFinger = (pull: Pull, pick: Pick | undefined): Pull => {
      const own = pick && studio.views.get(pick.body), like = touched && pick && touched.pick.body === pick.body && touched.pick.kind === pick.kind ? touched : null;
      const straight = pick?.kind === "face" ? own?.face(pick.id)?.surfaceType === "plane" : pick?.kind === "edge" && own?.edge(pick.id)?.curveType === "line";
      const at = like && straight ? like.at.clone().addScaledVector(pull.way, pull.way.dot(pull.at.clone().sub(like.at))) : pull.at;
      // Across the way it is pulled on the screen, towards the middle.
      const a = stage.project(at), b = stage.project(at.clone().addScaledVector(pull.way, 20 * stage.pixelSize(at))), far = Math.hypot(b.x - a.x, b.y - a.y), side = (touched?.side ?? 1) * BESIDE;
      const flat = !pull.dot && !pull.skip && far > 4 && Math.abs(b.x - a.x) > Math.abs(b.y - a.y);
      return { ...pull, at, beside: flat ? { x: 0, y: -BESIDE } : { x: side, y: 0 } };
    };
    const settle = () => {
      const { selection, tool, step } = studio.ui.get();
      const moving = !tool || tool.id === "move" ? (tool ? tool.state.get().picks.flatMap((pick) => studio.session?.body(pick.body) ?? []) : studio.selectedBodies()).filter((body) => !body.locked && body.visible && studio.session?.snapshot.past === null) : [];
      // One step among several shows its own sizes, without the handles that move the whole body.
      const whole = tool ? true : selection.every((pick) => pick.kind === "body") && !(step && (studio.selectedBody()?.features?.length ?? 0) > 1);
      // The handles would be under the finger that turns the view. Move brings them.
      mover.attach(whole && (tool || !small.get().on) ? moving.flatMap((body) => studio.views.get(body.id) ?? []) : []);
      resizer.attach(!tool && whole && moving.length === 1 && !small.get().several ? studio.views.get(moving[0].id) ?? null : null);
      const mine = gripOf(), held = tool ?? mine;
      arrow.set([...(held?.pulls() ?? []), ...(besides()?.pulls() ?? [])].map((pull) => (small.get().on && held?.quick ? besideFinger(pull, held.state.get().picks[0]) : pull)));
      marks.set(tool?.marks() ?? []);
      sheet.set(tool?.sheet() ?? null);
      lens.set(tool?.lens() ?? null);
      measure.set(rulerFrame());
      showNotes();
      showDims();
    };

    /** Wait until the pointer really pulls: a click must not start a drag. */
    const whenPulled = (event: PointerEvent, run: () => void) => {
      const stop = () => { window.removeEventListener("pointermove", pull); window.removeEventListener("pointerup", stop); };
      const pull = (move: PointerEvent) => {
        if (Math.hypot(move.clientX - event.clientX, move.clientY - event.clientY) < 5) return;
        stop();
        pointer.forget();
        stage.controls.enabled = false;
        run();
      };
      window.addEventListener("pointermove", pull);
      window.addEventListener("pointerup", stop);
      stage.controls.enabled = false;
    };
    const everyday: PointerMode = {
      edges: true,
      get corners() { const takes = taking(); return takes === "corner" ? 28 : takes === "whole" || small.get().on ? 0 : 10; },
      // The first click takes the body. Once it is selected, clicks reach its faces and edges.
      want: (hit): Pick | null => {
        const body = hit.view.id, takes = taking();
        if (takes !== "whole" && !small.get().several && !scanned(hit.view.body)) return hit.corner ? { body, kind: "point", id: hit.corner } : takes === "corner" ? null : takes === "side" ? hit.face ? { body, kind: "face", id: hit.face } : null : hit.edge ? { body, kind: "edge", id: hit.edge } : null;
        const inside = !small.get().on && studio.ui.get().selection.some((pick) => pick.body === body);
        if (inside && hit.edge) return { body, kind: "edge", id: hit.edge };
        if (inside && hit.face) return { body, kind: "face", id: hit.face };
        return { body, kind: "body" };
      },
      click: (picked, event, hit) => {
        if (small.get().several) return picked && studio.toggle({ body: picked.body, kind: "body" });
        if (!picked) return studio.select([]);
        if (small.get().on && !(event.shiftKey || event.ctrlKey || event.metaKey)) {
          const again = hit && grip.get().tool, one = again && again.state.get().picks[0];
          if (again instanceof EdgeTool && !again.edit && one?.body === picked.body && picked.kind === "edge" && again.again(picked)) return;
          touched = hit && { pick: picked, at: hit.point.clone(), side: event.clientX > stage.host.getBoundingClientRect().left + stage.host.clientWidth / 2 ? -1 : 1 };
          if (picked.kind !== "body") {
            const host = stage.host.getBoundingClientRect();
            stage.touched = hit && { at: hit.point.clone(), x: event.clientX - host.left, y: event.clientY - host.top, ends: () => arrow.all.flatMap(({ ends }) => ends) };
            studio.select([picked]);
            requestAnimationFrame(() => requestAnimationFrame(() => { if (stage.touched) stage.keepPlace(); })); // the size of the view did not change
          }
          return grip.get().tool ? prefs.set({ touched: true }) : bodyMenu(picked, event, taking() === "whole" && !scanned(studio.session?.body(picked.body))); // what has no handle has its wheel
        }
        if (event.shiftKey || event.ctrlKey || event.metaKey) return studio.toggle(picked.kind === "body" || !studio.ui.get().selection.some((pick) => pick.kind === "body") ? picked : { body: picked.body, kind: "body" });
        const { tool: held } = grip.get();
        if (held instanceof EdgeTool && !held.edit && held.state.get().picks.some((one) => one.kind === picked.kind && one.body === picked.body) && held.again(picked)) return;
        studio.select(picked.kind === "body" && !event.altKey ? studio.whole(picked.body) : [picked]);
      },
      press: (event, hit) => {
        if (event.pointerType === "touch") return false; // one finger turns the view, also over a body
        const body = hit && studio.session?.body(hit.view.id);
        if (!hit || !body || body.locked || studio.session?.snapshot.past !== null || event.shiftKey || event.ctrlKey || event.metaKey) return false;
        const part = everyday.want(hit);
        whenPulled(event, () => {
          // Where a click takes a part of it, a pull does too. Its handle follows the hand from here.
          if (prefs.get().takes !== "whole" && part && part.kind !== "body") { studio.select([part]); return arrow.grab(event); }
          const held = studio.selectedBodies().some((other) => other.id === body.id);
          if (!held) studio.select(studio.whole(body.id));
          mover.slide(studio.selectedBodies().filter((other) => !other.locked).flatMap((other) => studio.views.get(other.id) ?? []), hit.point);
        });
        return false;
      },
      hold: (hit, event) => {
        if (small.get().several) return;
        if (!hit) return viewMenu(event);
        studio.select(studio.whole(hit.view.id));
        bodyMenu({ body: hit.view.id, kind: "body" }, event);
      },
      menu: (hit, event) => {
        if (!hit) return viewMenu(event);
        const body = hit.view.id;
        bodyMenu(hit.edge ? { body, kind: "edge", id: hit.edge } : hit.face ? { body, kind: "face", id: hit.face } : { body, kind: "body" }, event);
      },
    };
    pointer.mode = everyday;

    const recolor = () => {
      stage.setColors(stageColors());
      const css = getComputedStyle(document.documentElement);
      studio.edges = css.getPropertyValue("--stage-edge").trim();
      dims.color = css.getPropertyValue("--text-quiet").trim();
      const color = (name: string) => css.getPropertyValue(name).trim();
      sheet.colors = { loose: color("--select"), set: color("--text"), part: color("--text-quiet"), picked: "#ffb02e", bad: color("--bad"), paper: color("--stage") };
    };
    recolor();

    view.current = { stage, pointer, mover, dims, resizer, arrow };
    studio.everyday = everyday;
    studio.attach(stage);
    studio.repaint = () => { const { tool } = studio.ui.get(); sheet.set(tool?.sheet() ?? null); lens.set(tool?.lens() ?? null); if (tool instanceof Note) showNotes(); };
    // Left and right follow the axis that runs across the window, up and down the other one. Seen from the side, up is up.
    studio.step = (key, fine) => {
      const views = studio.selectedBodies().filter((body) => !body.locked && body.visible).flatMap((body) => studio.views.get(body.id) ?? []);
      if (!views.length || studio.session?.snapshot.past !== null) return false;
      const across = new Vector3(), up = new Vector3(), back = new Vector3(), grid = prefs.get().grid / (fine ? 10 : 1);
      studio.ground.invert().multiply(stage.camera.matrixWorld).extractBasis(across, up, back);
      const side: 0 | 1 = Math.abs(across.x) >= Math.abs(across.y) ? 0 : 1, away: 0 | 1 = side ? 0 : 1, level = Math.abs(back.z) < 0.3;
      if (key === "ArrowLeft" || key === "ArrowRight") mover.nudge(views, side, Math.sign(across.getComponent(side)) * (key === "ArrowRight" ? grid : -grid));
      else if (key.startsWith("Page") || level) mover.nudge(views, 2, key.endsWith("Up") ? grid : -grid);
      else mover.nudge(views, away, Math.sign(up.getComponent(away)) * (key === "ArrowUp" ? grid : -grid));
      return true;
    };
    void stage.warm(...samples()).then(() => warmThumb(stage));
    const flag = () => flags.set(checks.found().map(({ key, number, note, at, body, ...rest }) => { const view = studio.views.get(body)!, own = new Vector3(...at); return { key, number, text: note, at: own.clone().applyMatrix4(view.group.matrix), out: view.outwardNear(own).transformDirection(view.group.matrix), on: checks.state.get().on === key, press: () => checks.fly({ key, number, note, at, body, ...rest }) }; }));
    const unflag = checks.state.subscribe(flag);
    // While the AI builds, the pieces that are not there yet stand as outlines, and the view makes room for all of them.
    const ghosts = new Ghosts(stage);
    let planned = "";
    const plan = () => {
      const { talk } = chat.get(), pieces = talk?.state === "working" ? talk.plan : [], now = JSON.stringify(pieces.map(({ from, to }) => [from, to]));
      if (!pieces.length && !planned) return;
      ghosts.show(pieces, stageColors().accent, window.matchMedia("(prefers-reduced-motion: reduce)").matches);
      if (planned !== now && prefs.get().follow && (pieces.length || !stage.inView(stage.contentBox()))) stage.frame(stage.contentBox());
      planned = pieces.length ? now : "";
    };
    plan();
    studio.afterShow.add(settle);
    const command = () => {
      const { tool } = studio.ui.get();
      const mode = tool?.mode ?? everyday, { pulls } = mode;
      pointer.mode = !pulls ? mode : { ...mode, press: (event, hit) => {
        if (hit && event.pointerType !== "touch" && mode.want(hit) && !event.shiftKey && !event.ctrlKey && !event.metaKey) whenPulled(event, () => { if (pulls(hit, event)) arrow.grab(event); });
        return false;
      } };
      settle();
    };
    studio.afterTool.add(command);
    let last = studio.ui.get(), { cut } = last;
    section.set(cut && planeOf(cut));
    studio.uncut = (run) => section.without(run);
    const stops = [
      studio.ui.subscribe(() => {
        const now = studio.ui.get(), changed = now.selection !== last.selection || now.step !== last.step || now.tool !== last.tool || now.toolTick !== last.toolTick || now.ruler !== last.ruler;
        last = now;
        if (now.cut !== cut) section.set((cut = now.cut) && planeOf(cut));
        if (changed) settle();
      }),
      prefs.subscribe(() => { requestAnimationFrame(recolor); showDims(); }),
      chat.subscribe(plan),
      stage.onFrame(() => { if (mover.dragging ? studio.ui.get().ruler : stage.controls.enabled) showDimsWhenTurned(); }),
    ];
    // The sizes sit on the near side of the body, so they change sides as the view turns.
    let side = "";
    const showDimsWhenTurned = () => {
      const p = stage.camera.position, now = `${Math.sign(p.x)}${Math.sign(p.y)}${Math.round(Math.atan2(p.y, p.x) * 6)}/${studio.ui.get().tool?.id === "sketch" ? Math.round(Math.log2(p.distanceTo(stage.controls.target)) * 3) : ""}`;
      if (now === side && !mover.dragging) return;
      side = now;
      showDims();
    };
    command();
    (window as unknown as { forma: unknown }).forma = { studio, view };

    return () => {
      stops.forEach((stop) => stop());
      studio.afterShow.delete(settle);
      studio.afterTool.delete(command);
      studio.step = () => false;
      studio.detach();
      pointer.dispose();
      mover.dispose();
      resizer.dispose();
      arrow.dispose();
      marks.dispose();
      sheet.dispose();
      section.dispose();
      flags.dispose();
      lens.dispose();
      measure.dispose();
      notes.dispose();
      ghosts.dispose();
      unflag();
      dims.dispose();
      stage.dispose();
      view.current = null;
    };
  }, []);

  return <div ref={host} className="stage" role="application" aria-label="3D view" />;
}
