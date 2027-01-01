// The workshop for scanned shapes: the questions of a file, and what matters before a print.

import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, FileInput, KeyRound, Shapes, Stamp, Type } from "lucide-react";
import { runCheck } from "@/doc/service";
import type { Body, CheckKind, CheckResult } from "@/doc/types";
import { Lettering } from "@/tools/Lettering";
import { Base, Ring } from "@/tools/workshop";
import { checks } from "./checks";
import { Dialog } from "./controls";
import { pickFile } from "./files";
import { useSnapshot } from "./hooks";
import { scanned } from "./scan";
import { studio } from "./studio";
import { formatLength } from "./units";

const close = () => studio.ui.set({ dialog: null });

/** Asked once, when a file is far too small or far too large for millimetres. */
export function UnitDialog() {
  const bodies = studio.selectedBodies().filter(scanned), size = bodies.length ? [0, 1, 2].map((i) => Math.max(...bodies.map((body) => studio.entry(body.id)!.measured.size[i]))) : null;
  if (!size) return null;
  const long = Math.max(...size), says = (by: number) => size.map((mm) => formatLength(mm * by)).join(" by ");
  const ways = long < 5 ? [{ by: 25.4, label: "It was drawn in inches" }, ...(long < 0.5 ? [{ by: 1000, label: "It was drawn in metres" }] : [])] : [{ by: 1 / 25.4, label: "Its inches were counted twice" }, { by: 0.001, label: "It was drawn in thousandths of a millimetre" }];
  const make = (by: number) => {
    close();
    const ops = bodies.map((body) => studio.resizeOp(body, [by, by, by], [0, 0, 0], ""));
    void studio.op({ op: "batch", args: { ops }, label: `Made it ${says(by)}` }).then(() => studio.dropToBed()).then(() => studio.stage?.frame(studio.stage.contentBox()));
  };
  return (
    <Dialog label="How large is it?" close={close} className="ask-dialog unit-dialog">
      <h2>How large is it?</h2>
      <p>This kind of file does not say which unit it is in. In millimetres it would be very {long < 5 ? "small" : "large"}.</p>
      <div className="ways">
        {ways.map(({ by, label }) => <button key={label} type="button" className="button" onClick={() => make(by)}><b>{says(by)}</b><span>{label}</span></button>)}
        <button type="button" className="button" onClick={close}><b>{says(1)}</b><span>Millimetres are right</span></button>
      </div>
    </Dialog>
  );
}

export function JoinDialog() {
  return (
    <Dialog label="Join" close={close} className="ask-dialog">
      <h2>What should it be joined to?</h2>
      <p>There is one shape here. Bring in a second one, move it until the two run into each other, and press Join again.</p>
      <div className="actions end"><button type="button" className="button" onClick={() => studio.ui.set({ dialog: "add" })}><Shapes size={16} aria-hidden />Add a Shape</button><button type="button" className="button main" autoFocus onClick={() => { close(); pickFile(); }}><FileInput size={16} aria-hidden />Open a File</button></div>
    </Dialog>
  );
}

const ADDS = [
  { label: "Key Ring", about: "A ring to hang it on", icon: KeyRound, run: () => studio.openTool(new Ring()) },
  { label: "Base With a Name", about: "It stands on a plate that says who it is", icon: Stamp, run: () => studio.openTool(new Base()) },
  { label: "Words", about: "Raised or sunk, anywhere on it", icon: Type, run: () => studio.openTool(new Lettering()) },
  { label: "Any Shape", about: "A box, a ball, a gear, a screw", icon: Shapes, run: () => studio.ui.set({ dialog: "add" }) },
];
export function AttachDialog() {
  return (
    <Dialog label="Add to it" close={close} className="ask-dialog attach-dialog">
      <h2>What do you want to add?</h2>
      <div className="ways">{ADDS.map(({ label, about, icon: Icon, run }) => <button key={label} type="button" className="button" onClick={() => { close(); run(); }}><Icon size={24} aria-hidden /><b>{label}</b><span>{about}</span></button>)}</div>
    </Dialog>
  );
}

const PEG = /, pin \d+$/, PIECE = /, piece \d+$/, KINDS: CheckKind[] = ["room", "stand", "walls"]; // what matters most comes first
const word = (bodies: Body[]) => (bodies.every(({ name }) => PIECE.test(name)) ? "piece" : bodies.every(({ name }) => PEG.test(name)) ? "peg" : "body");
const many = (n: number, one: string) => `${n} ${n === 1 ? one : one === "body" ? "bodies" : `${one}s`}`;
/** "2 pieces and 2 pegs": the pegs are counted apart, as the line about the print leaves them out. */
export function counted(bodies: Body[]) {
  const pegs = bodies.filter(({ name }) => PEG.test(name)), rest = bodies.filter(({ name }) => !PEG.test(name));
  return [rest, pegs].filter((some) => some.length).map((some) => many(some.length, word(some))).join(" and ");
}
/** One line about the print, for what is about to be saved. */
export function PrintLine({ bodies }: { bodies: Body[] }) {
  const { doc } = useSnapshot(), rest = bodies.filter(({ name }) => !PEG.test(name)), ids = rest.map(({ id }) => id), about = `${doc.rev} ${ids}`, [found, setFound] = useState<{ about: string; results: CheckResult[] } | null>(null);
  useEffect(() => {
    let over = false;
    const project = studio.session?.project;
    if (project && ids.length) void checks.load().then(() => runCheck(project, KINDS, { bodies: ids, printer: checks.printer() })).then(({ results }) => { if (!over) setFound({ about, results }); }).catch(() => { if (!over) setFound({ about, results: [] }); });
    return () => { over = true; };
  }, [about]);
  if (!ids.length || (found?.about === about && !found.results.length)) return null;
  if (found?.about !== about) return <p className="print-line" role="status"><span className="spinner" aria-hidden />Looking at how it will print</p>;
  const bad = KINDS.flatMap((kind) => found.results.filter((one) => one.kind === kind && one.verdict === "fail"))[0];
  const stand = found.results.find((one) => one.kind === "stand"), all = rest.length > 1 && stand?.verdict === "pass";
  return (
    <p className="print-line" role="status" data-verdict={bad ? "fail" : "pass"}>
      {bad ? <CircleAlert size={16} aria-hidden /> : <CircleCheck size={16} aria-hidden />}
      <span>{bad ? bad.summary : `Ready to print. ${all ? `${rest.length === 2 ? "Both" : "All"} ${many(rest.length, word(rest)).replace(/^2 /, "")} pass.` : stand?.summary ?? ""}`}</span>
    </p>
  );
}
