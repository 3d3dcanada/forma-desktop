// Words and lines on a side of a part, for whoever looks at it. They are kept with the part, are on its picture and its
// drawing, and never in what is made. A click says where words go; holding and moving draws a line.

import * as THREE from "three";
import type { Note as Written, Op, Vec3 } from "@/doc/types";
import { did } from "@/ui/guide";
import { round, studio, type Pick } from "@/ui/studio";
import type { NoteMark } from "@/view/Notes";
import { pick, type Hit } from "@/view/picking";
import type { PointerMode } from "@/view/Pointer";
import { Tool, type Field, type Key } from "./Tool";

const MOST = 500, STILL = 6, STEP = 3; // points in a line, and CSS pixels: less is a click, and from point to point
const own = (at: THREE.Vector3): Vec3 => at.toArray().map((value) => round(value, 4)) as Vec3;

export class Note extends Tool {
  readonly id = "note";
  readonly title = "Note";
  readonly live = true; // a line is kept when the hand lets go
  most = 0;
  /** Where the words go, or the line under the hand. */
  private spot: { body: string; note: Written } | null = null;
  private let: (() => void) | null = null;

  /** With `old`, a note that is there already. */
  constructor(private old: { body: string; at: number } | null = null) {
    const note = old ? studio.session?.body(old.body)?.notes?.[old.at] : undefined;
    super({ text: note?.text ?? "" });
    if (old && note) this.spot = { body: old.body, note };
  }

  stop() { this.let?.(); super.stop(); }

  prompt() { return this.spot ? "Type what it should say" : "Click a side to write on it, or hold and draw a line"; }
  get asks() { return this.spot && !this.let ? null : this.prompt(); }
  fields(): Field[] { return this.spot && !this.let ? [{ key: "text", label: "Note", kind: "text", value: "", near: true }] : []; }
  takes() { return false; }
  want(hit: Hit): Pick { return { body: hit.view.id, kind: "body" }; }
  near() {
    const view = this.spot && studio.views.get(this.spot.body);
    return view ? this.spot!.note.points.map((point) => new THREE.Vector3(...point).applyMatrix4(view.group.matrix)) : [];
  }
  protected still() { return []; }
  async ok() { if (this.op()) await super.ok(); else if (this.old) this.drop(); else studio.closeTool(); }
  protected afterwards() {}

  /** What stands on the part while it is written. */
  get drafted(): NoteMark | null {
    const view = this.spot && studio.views.get(this.spot.body);
    return view ? { key: "draft", view, note: this.written(), on: true } : null;
  }
  /** The one that is changed is shown as the draft. */
  hidesNote(body: string, at: number) { return this.old?.body === body && this.old.at === at; }

  private written(): Written {
    const text = String(this.state.get().values.text ?? "").replace(/\s+/g, " ").trim().slice(0, 200), { text: _, ...note } = this.spot!.note;
    return { ...(text && !this.let ? { text } : {}), ...note };
  }
  private change(notes: Written[], body: string): Op { return { op: "body.update", body, args: { notes } }; }
  op(): Op | null {
    if (!this.spot || this.let) return null;
    const note = this.written(), { body } = this.spot, notes = studio.session?.body(body)?.notes ?? [];
    if (!note.text && note.points.length < 2) return null;
    return this.change(this.old ? notes.map((one, i) => (i === this.old!.at ? note : one)) : [...notes, note], body);
  }

  get mode(): PointerMode {
    return { edges: false, want: (hit) => this.want(hit), plain: () => true, cursor: "", click: () => {}, press: (event, hit) => this.begin(event, hit), cancel: () => this.lift() };
  }
  /** A second finger: the first one was not drawing. */
  private lift() { if (this.let) { this.let(); this.spot = null; this.refresh(); studio.repaint(); } }

  private begin(event: PointerEvent, hit: Hit | null) {
    const { stage } = studio;
    if (!stage || !hit) return false;
    const { view } = hit, back = view.group.matrix.clone().invert(), points: Vec3[] = [own(hit.point.clone().applyMatrix4(back))];
    let x = event.clientX, y = event.clientY, far = 0;
    if (this.old) { this.old = null; this.state.set({ values: { text: "" } }); } // a press elsewhere begins a new one
    this.spot = { body: view.id, note: { points, out: hit.normal.toArray().map((value) => round(value, 6)) as Vec3 } };
    const move = (next: PointerEvent) => {
      if (next.pointerId !== event.pointerId || Math.hypot(next.clientX - x, next.clientY - y) < STEP) return;
      far = Math.max(far, Math.hypot(next.clientX - event.clientX, next.clientY - event.clientY));
      x = next.clientX; y = next.clientY;
      const on = pick(stage, [view], x, y, { edges: false });
      if (!on) return;
      points.push(own(on.point.applyMatrix4(back)));
      this.spot!.note = { ...this.spot!.note, points: [...points] };
      studio.repaint();
    };
    const up = (last: PointerEvent) => {
      if (last.pointerId !== event.pointerId) return;
      this.let?.();
      let line = points;
      if (far < STILL || line.length < 2) { this.spot!.note = { ...this.spot!.note, points: [points[0]] }; this.setValues({}); return studio.repaint(); }
      while (line.length > MOST) line = line.filter((_, i) => i % 2 === 0 || i === line.length - 1);
      const note = { points: line, out: this.spot!.note.out };
      this.spot = null;
      this.setValues({ text: "" });
      did("note");
      void studio.op(this.change([...(studio.session?.body(view.id)?.notes ?? []), note], view.id)); // a line is done when the hand lets go, and the next one can follow
    };
    this.let = () => { this.let = null; window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return true;
  }

  drop() {
    if (!this.old) return studio.closeTool();
    const { body, at } = this.old;
    studio.closeTool();
    void studio.op(this.change((studio.session?.body(body)?.notes ?? []).filter((_, i) => i !== at), body));
  }
  keys(): Key[] {
    if (this.spot && !this.let) return [{ label: "Take It Away", press: () => this.drop() }];
    const noted = studio.session?.snapshot.doc.bodies.filter((body) => body.notes?.length) ?? [];
    return noted.length ? [{ label: "Take All Notes Away", press: () => { studio.closeTool(); void studio.op({ op: "batch", args: { ops: noted.map((body) => this.change([], body.id)) }, label: "Took all notes away" }); } }] : [];
  }
}
