// The checks of the open project: what they found, and running them again when the part changes.

import * as THREE from "three";
import { ONLINE, readCheck, readConfig, runCheck, type Printer } from "@/doc/service";
import type { CheckKind, CheckPlace, CheckResult } from "@/doc/types";
import { prefs } from "./prefs";
import { Store } from "./store";
import { message, studio } from "./studio";

export type Found = CheckPlace & { kind: CheckKind; key: string; number: number };
type State = { results: Partial<Record<CheckKind, CheckResult>>; busy: ReadonlySet<CheckKind>; problem: string | null; printers: Printer[]; usual: { printer: string; clearance: number }; on: string | null; rev: number };

const QUICK: CheckKind[] = ["walls", "overhang", "room", "stand", "interference", "fit"]; // as the panel lists them
const EMPTY: State = { results: {}, busy: new Set(), problem: null, printers: [], usual: { printer: "", clearance: 0.2 }, on: null, rev: -1 };
const REST = 500; // ms without a change before the checks run again

class Checks {
  readonly state = new Store<State>(EMPTY);
  private run = 0;
  private slicing = 0;
  private timer = 0;

  /** Learn which printers there are, once. */
  async load() {
    if (this.state.get().printers.length) return true;
    try {
      const { printers, printer, clearanceMm } = await readConfig();
      this.state.set({ printers, usual: { printer: printer.id, clearance: clearanceMm } });
      return true;
    } catch (error) { this.state.set({ problem: message(error).text }); return false; }
  }

  /** The panel has opened, or the part under it is another one now. */
  async watch(rev: number) {
    const { rev: old } = this.state.get();
    if (!(await this.load()) || rev === old) return;
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.start(), old < 0 ? 0 : REST);
  }
  /** Nothing of it is kept for another project, or while the panel is closed. */
  clear() {
    window.clearTimeout(this.timer);
    this.run += 1;
    this.slicing += 1;
    const { printers, usual } = this.state.get();
    this.state.set({ ...EMPTY, printers, usual });
  }

  start() {
    void this.ask(QUICK);
    void this.slice();
  }
  /** For another gap or another printer. */
  again(kinds: CheckKind[]) {
    void this.ask(kinds.filter((kind) => kind !== "slice"));
    if (kinds.includes("slice")) void this.slice();
  }

  printer() {
    const { printer, printerSize } = prefs.get(), { usual } = this.state.get(), id = printer || usual.printer;
    return id === "own" ? { size: printerSize } : { id };
  }
  /** The printer that was chosen, and what fits into it. */
  machine() {
    const { id, size } = this.printer(), one = this.state.get().printers.find((printer) => printer.id === (id ?? "own"));
    return one ? { name: size ? "printer" : one.name, size: size ?? one.size } : null;
  }
  clearance() { return prefs.get().clearance ?? this.state.get().usual.clearance; }

  private busy(kinds: CheckKind[], on: boolean) {
    const busy = new Set(this.state.get().busy);
    for (const kind of kinds) if (on) busy.add(kind); else busy.delete(kind);
    this.state.set({ busy });
  }
  private take(results: CheckResult[]) {
    this.state.set({ results: { ...this.state.get().results, ...Object.fromEntries(results.map((result) => [result.kind, result])) } });
  }

  private async ask(kinds: CheckKind[]) {
    const { session } = studio, mine = (this.run += 1), rev = session?.snapshot.doc.rev ?? 0;
    if (!session || !kinds.length) return;
    // An earlier question that is still open is not waited for, so what it asked is asked again.
    const all = [...new Set([...this.state.get().busy, ...kinds])].filter((kind) => kind !== "slice");
    this.busy(all, true);
    this.state.set({ problem: null, rev });
    try {
      const { results } = await runCheck(session.project, all, { clearance: this.clearance(), printer: this.printer() });
      if (mine === this.run) this.take(results);
    } catch (error) {
      if (mine === this.run) this.state.set({ problem: message(error).text, results: {} });
    }
    if (mine === this.run) this.busy(all, false);
  }

  /** The slicer takes seconds, so its answer comes later. */
  private async slice() {
    const { session } = studio, mine = (this.slicing += 1), now = () => mine === this.slicing;
    if (!session || ONLINE) return; // there is no slicer there
    this.busy(["slice"], true);
    try {
      const { results, job } = await runCheck(session.project, ["slice"], { printer: this.printer() });
      let answer = results[0];
      while (job && now()) {
        await new Promise((done) => window.setTimeout(done, 700));
        const { done, result } = now() ? await readCheck(session.project, job) : { done: true, result: undefined };
        if (done) { if (result) answer = result; break; }
      }
      if (now()) this.take([answer]);
    } catch (error) {
      if (now()) this.state.set({ problem: message(error).text });
    }
    if (now()) this.busy(["slice"], false);
  }

  /** Every place that is wrong, numbered from 1 in the order of the panel. */
  found(): Found[] {
    const { results } = this.state.get();
    return ([...QUICK, "slice"] as CheckKind[]).flatMap((kind) => (results[kind]?.verdict === "fail" ? results[kind].places.map((place, i) => ({ ...place, kind, key: `${kind}-${i}` })) : [])).filter((place) => studio.views.has(place.body)).map((place, i) => ({ ...place, number: i + 1 }));
  }

  /** Bring a place into the middle, seen from the side it can be seen from. */
  fly(place: Found) {
    const { stage } = studio, view = studio.views.get(place.body);
    this.state.set({ on: place.key });
    if (!stage || !view) return;
    const own = new THREE.Vector3(...place.at), at = own.clone().applyMatrix4(view.group.matrix), out = view.outwardNear(own).transformDirection(view.group.matrix), eye = stage.camera.position.clone().sub(stage.controls.target).normalize();
    if (eye.dot(out) < 0.35) {
      // Turn no further than needed, and never look straight up or down.
      const side = eye.clone().addScaledVector(out, -eye.dot(out));
      eye.copy(out).multiplyScalar(0.75).add(side.lengthSq() > 1e-6 ? side.normalize().multiplyScalar(0.65) : new THREE.Vector3(0.45, -0.45, 0.2));
    }
    const reach = Math.max(4, view.worldBox().getSize(new THREE.Vector3()).length() * 0.16);
    stage.frame(new THREE.Box3().setFromCenterAndSize(at, new THREE.Vector3().setScalar(reach)), { direction: eye });
  }
}

export const checks = new Checks();
