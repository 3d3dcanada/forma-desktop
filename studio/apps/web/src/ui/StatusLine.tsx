// The line at the bottom: what the next click will do, and the settings that change what it does.

import { Magnet, Maximize, Square, X } from "lucide-react";
import { useEffect, useState } from "react";
import { atWork, chat } from "./chat";
import { command, run } from "./commands";
import { grip } from "./grip";
import { prefs } from "./prefs";
import { useHint } from "./Phone";
import { small, tap } from "./small";
import { useStore } from "./store";
import { TAKES } from "./takes";
import { studio } from "./studio";
import { stopBuilding } from "@/doc/service";
import { useSnapshot, useUi } from "./hooks";
import { formatLength } from "./units";

/** The work that ends when it is asked to. */
const STOPS = new Set(["build", "check", "import"]);
const GRIDS_MM = [0.1, 0.5, 1, 2, 5, 10], GRIDS_IN = [1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2].map((inch) => inch * 25.4);

function advice(empty: boolean) {
  const { selection, tool, pulling, panel } = studio.ui.get();
  if (pulling === "keys") return "One step of the grid, or a tenth with Shift. Page Up and Page Down lift and lower. Escape puts it back";
  if (pulling) return `Type ${pulling === "move" ? "a distance" : "an angle"} to set it exactly. Shift is finer, Alt lets go of the snapping, Escape puts it back`;
  if (tool) return tool.asks && !small.get().on ? "Escape puts it away. Drag beside the part to turn" : tool.prompt(); // the card asks
  if (panel === "drawing") return "The sheet follows the part. Close it to go back to the 3D view";
  if (empty) return "Pull a shape onto the workplane, or press one to add it";
  if (!selection.length && prefs.get().takes !== "whole") return `Click ${{ side: "any side to pull it", edge: "any edge to round it", corner: "any corner to move it", whole: "" }[prefs.get().takes]}. Drag beside the part to turn`;
  if (!selection.length) return studio.ui.get().cut ? "Click to select. Drag to turn" : "Click to select. Drag to turn, right-drag to move, scroll to zoom"; // the key of the section takes the room
  if (selection.length > 1) return `${selection.length} selected. Shift-click adds or takes away`;
  if (selection[0].kind === "body") return studio.selectedBody()?.locked ? "This body is locked. Unlock it in the list to change it" : studio.selectedBody()?.hole ? "Slide the hole into a part, then press Cut It Out" : "Drag to slide it, or click a side or an edge of it";
  if (selection[0].kind === "point") return "Drag the dot, pull an arrow, or type where it goes";
  return selection[0].kind === "face" && grip.get().tool?.family === "edge" ? "Pull the ring or type a size. At nought it is gone" : selection[0].kind === "face" ? "Pull the arrow or type how far. Shift-click adds a side" : "Pull the ring to round it, or an arrow to move it";
}

/** A nudge steps aside after a while, and a job counts its seconds. */
function usePassing(nudge: { at: number } | null, job: object | undefined) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!nudge && !job) return;
    const timer = window.setInterval(() => { if (nudge && Date.now() - nudge.at > 6000) studio.ui.set({ nudge: null }); tick((n) => n + 1); }, 1000);
    return () => window.clearInterval(timer);
  }, [nudge, job]);
}
const going = (job: { label?: string; note?: string; since: number }) => `${[job.label, job.note].filter(Boolean).join(": ")} (${Math.round((Date.now() - job.since) / 1000)} s)`;

/** On a phone: over the part, and only when there is something to say. */
export function PhoneLine() {
  const { asleep, live, past, jobs } = useSnapshot(), { nudge, busy, cut, plane, ruler, tool, project } = useUi((ui) => ui), hint = useHint();
  const works = useStore(chat, atWork), job = works ? undefined : [...jobs.values()].at(-1), mine = tool ? null : nudge; // an open tool says it in its own line
  usePassing(nudge, job);
  const text = job ? going(job) : busy ?? mine?.text ?? (past !== null ? "This is an earlier version. Go back to now to change it" : hint);
  const cuts = cut && tool?.id !== "section";
  if (!text && !asleep && (live || asleep) && !cuts && !plane && !ruler) return null;
  return (
    <div className="phone-line">
      {text && <p role="status" className={mine && !busy && !job ? "nudge" : ""}>{(busy || job) && <span className="spinner" aria-hidden />}{tap(text)}</p>}
      {job && STOPS.has(job.job) && project && Date.now() - job.since > 2000 && <button type="button" className="button" onClick={() => void stopBuilding(project).catch((error) => studio.fail(error))}><Square size={14} aria-hidden />Stop</button>}
      {asleep && !text && <p>Asleep. The next thing you do wakes GaryCAD</p>}
      {!live && !asleep && <p className="nudge">Reconnecting…</p>}
      {cuts && <button type="button" className="button" onClick={() => studio.ui.set({ cut: null })}><X size={16} aria-hidden />Whole Part Again</button>}
      {ruler && <button type="button" className="button" onClick={() => studio.ui.set({ ruler: null })}><X size={16} aria-hidden />Ruler Away</button>}
      {plane && <button type="button" className="button laid" aria-label={`The workplane lies on the ${plane.words}. Put it back`} onClick={() => studio.layPlane(null)}><X size={16} aria-hidden /><span>Grid on {plane.words}</span></button>}
    </div>
  );
}

export function StatusLine() {
  const { asleep, doc, live, past, jobs } = useSnapshot(), { nudge, busy, cut, plane, ruler, tool, project } = useUi((ui) => ui);
  const { snap, grid, units, takes } = useStore(prefs, (state) => state);
  const works = useStore(chat, atWork), job = works ? undefined : [...jobs.values()].at(-1); // what the AI is at stands over the 3D view
  usePassing(nudge, job);
  const grids = units === "in" ? GRIDS_IN : GRIDS_MM, near = grids.find((value) => Math.abs(value - grid) < 1e-6);
  const text = (job ? going(job) : busy ?? nudge?.text ?? (past !== null ? "This is an earlier version. Go back to now to change it" : advice(!doc.bodies.length)));
  return (
    <footer className="status">
      <p role="status" className={nudge && !busy && !job ? "nudge" : ""}>{(busy || job) && <span className="spinner" aria-hidden />}{tap(text)}</p>
      {job && STOPS.has(job.job) && project && Date.now() - job.since > 2000 && <button type="button" className="status-switch stop" title="Stop. The part stays as it was" onClick={() => void stopBuilding(project).catch((error) => studio.fail(error))}><Square size={12} aria-hidden />Stop</button>}
      {asleep && <span title="Nothing is lost. The next thing you do wakes GaryCAD">Asleep</span>}
      {!live && !asleep && <span className="offline" title="The studio is not hearing about changes. It keeps trying.">Reconnecting…</span>}
      {cut && tool?.id !== "section" && <button type="button" className="status-switch on" title="Show the whole part again" onClick={() => studio.ui.set({ cut: null })}><X size={13} aria-hidden />Section</button>}
      {ruler && <button type="button" className="status-switch on" title="Put the ruler away" onClick={() => studio.ui.set({ ruler: null })}><X size={13} aria-hidden />Ruler</button>}
      {plane && <button type="button" className="status-switch on laid" title={`The workplane lies on the ${plane.words}. Put it back on the ground`} onClick={() => studio.layPlane(null)}><X size={13} aria-hidden /><span>Workplane: {plane.words}</span></button>}
      {!tool && doc.bodies.length > 0 && past === null && <div className="segments takes" role="radiogroup" aria-label="A click takes">
        {TAKES.map(({ value, label, about }) => <button key={value} type="button" role="radio" aria-checked={takes === value} title={about} onClick={() => prefs.set({ takes: value })}>{label}</button>)}
      </div>}
      <button type="button" className="status-switch" data-command="fit" title="Show everything (0)" onClick={() => run(command("fit")!)}><Maximize size={13} aria-hidden />See All</button>
      <label className="grid-choice" title="Bodies and arrows stop at every step of this grid">Grid
        <select value={near ?? grid} onChange={(event) => prefs.set({ grid: Number(event.target.value) })}>{!near && <option value={grid}>{formatLength(grid)}</option>}{grids.map((value) => <option key={value} value={value}>{units === "in" ? `1/${Math.round(25.4 / value)} in` : formatLength(value)}</option>)}</select>
      </label>
      <button type="button" className={`status-switch${snap ? " on" : ""}`} aria-pressed={snap} title="Catch the grid and other bodies while moving. Hold Alt to let go for a moment" onClick={() => prefs.set({ snap: !snap })}><Magnet size={13} aria-hidden />Snap</button>
      <button type="button" className="status-switch" aria-label={`Units: ${units}. Change`} title="Change units" onClick={() => prefs.set({ units: units === "mm" ? "in" : "mm" })}>{units}</button>
    </footer>
  );
}
