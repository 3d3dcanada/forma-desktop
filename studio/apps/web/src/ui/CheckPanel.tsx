// Is the part right? Every check says what it looks for, what it found, and where.

import { useEffect } from "react";
import { CircleAlert, CircleCheck, CircleHelp, RotateCw, X } from "lucide-react";
import { ONLINE } from "@/doc/service";
import type { CheckKind } from "@/doc/types";
import { checks } from "./checks";
import { command, run } from "./commands";
import { Choice, IconButton, LengthBox } from "./controls";
import { useSnapshot } from "./hooks";
import { prefs } from "./prefs";
import { small } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";

const KINDS: Array<{ kind: CheckKind; title: string; about: string; two?: boolean }> = [
  { kind: "walls", title: "Thin walls", about: "A wall under 1.2 mm is only two or three lines of plastic and breaks or fails to print." },
  { kind: "overhang", title: "Overhangs", about: "An underside that leans out more than 45°, or a bridge over 15 mm, sags unless support holds it up." },
  { kind: "room", title: "Size of the printer", about: "Each body has to fit inside the space your printer can reach." },
  { kind: "stand", title: "How it stands", about: "A part needs something wide under it, and its weight above that, or it comes loose from the bed." },
  { kind: "interference", title: "Overlap", about: "Two bodies that share the same space cannot be put together.", two: true },
  { kind: "fit", title: "Gaps", about: "Printed parts come out a little fat, so a part that goes into another needs a gap on every side.", two: true },
  ...(ONLINE ? [] : [{ kind: "slice" as const, title: "Trial slice", about: "Your slicer plans the print, which shows if support is needed and how much filament it takes." }]),
];
const SAYS = { pass: { icon: CircleCheck, text: "Passed" }, fail: { icon: CircleAlert, text: "Needs a look" }, unknown: { icon: CircleHelp, text: "Not checked" } };

/** On a phone the place that was pressed is looked at with the page away: what was found stays till another page or tool opens. */
export function leaveChecks() {
  const { panel, screen } = studio.ui.get();
  if (!(small.get().on && screen === "project" && panel === "check")) checks.clear();
}

export function CheckPanel() {
  const { doc } = useSnapshot(), state = useStore(checks.state, (now) => now), { printer, printerSize, clearance } = useStore(prefs, (now) => now);
  const shown = doc.bodies.filter((body) => body.visible && !body.hole), chosen = printer || state.usual.printer, found = checks.found();
  useEffect(() => { void checks.watch(doc.rev); }, [doc.rev]);
  useEffect(() => leaveChecks, []);
  // What needs a look comes first.
  const order = KINDS.filter(({ two }) => !two || shown.length > 1).sort((a, b) => Number(state.results[b.kind]?.verdict === "fail") - Number(state.results[a.kind]?.verdict === "fail"));
  const change = (patch: Parameters<typeof prefs.set>[0], kinds: CheckKind[]) => { prefs.set(patch); checks.again(kinds); };
  return (
    <aside className="side right" aria-label="Check">
      <header className="side-head"><h2>Check</h2><span><IconButton small label="Check again" icon={RotateCw} off={!shown.length} onClick={() => shown.length && checks.start()} /><IconButton small label="Close the checks" icon={X} onClick={() => studio.showPanel("inspector")} /></span></header>
      <div className="side-body padded">
        <section>
          <div className="row tall"><label htmlFor="check-printer">Printer</label><Choice id="check-printer" label="Printer" value={chosen} options={state.printers.map(({ id, name }) => ({ value: id, label: name }))} set={(id) => change({ printer: id }, ["room", "slice"])} /></div>
          {chosen === "own" && <div className="triple">{["Width", "Depth", "Height"].map((name, i) => <label key={name}><span>{name}</span><LengthBox label={`${name} of the printer`} mm={printerSize[i]} min={1} set={(mm) => change({ printerSize: printerSize.map((old, at) => (at === i ? mm : old)) as [number, number, number] }, ["room", "slice"])} /></label>)}</div>}
          {shown.length > 1 && <div className="row"><label htmlFor="check-gap">Gap on each side</label><LengthBox id="check-gap" label="Gap on each side" mm={clearance ?? state.usual.clearance} min={0} set={(mm) => change({ clearance: mm }, ["fit"])} /></div>}
        </section>
        {state.problem && <div className="problem" role="alert"><p>{state.problem}</p></div>}
        {!shown.length && <p className="help">There is nothing to check yet. Add a shape, or show a body.</p>}
        {shown.length > 0 && order.map(({ kind, title, about }) => {
          const result = state.results[kind], busy = state.busy.has(kind), says = result && SAYS[result.verdict], Icon = says?.icon, places = found.filter((place) => place.kind === kind);
          return (
            <section key={kind} className="check" data-check={kind} data-verdict={busy ? "busy" : (result?.verdict ?? "none")} aria-busy={busy}>
              <h3>{busy || !Icon ? <span className="spinner" aria-hidden /> : <Icon size={16} aria-hidden />}{title}<small>{busy ? "Checking" : says?.text}</small></h3>
              <p className="help">{about}</p>
              {result && !busy && <p className="says">{result.summary}</p>}
              {kind === "room" && places[0] && !busy && <button type="button" className="button small" onClick={() => { studio.select([{ body: places[0].body, kind: "body" }]); run(command("split")!); }}>Split {studio.session?.body(places[0].body)?.name}</button>}
              {places.length > 0 && !busy && <ul>{places.map((place) => <li key={place.key}><button type="button" className={state.on === place.key ? "on" : ""} onClick={() => { checks.fly(place); if (small.get().on) studio.ui.set({ panels: false }); }}><b>{place.number}</b><span>{place.note}</span><small>{studio.session?.body(place.body)?.name}</small></button></li>)}</ul>}
            </section>
          );
        })}
      </div>
    </aside>
  );
}
