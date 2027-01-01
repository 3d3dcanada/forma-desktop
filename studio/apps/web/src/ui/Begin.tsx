// The first screen: three ways to begin, all the same size. Side by side on a computer; on a phone three equal keys, and the one
// that is picked lies open under them. What each of them makes ends up in one project, so they can be mixed.

import { useEffect, useRef, useState } from "react";
import { Box, FileInput, FolderHeart, Footprints, MessageSquarePlus, Nut, PencilRuler, Shapes, Sparkles } from "lucide-react";
import { ONLINE } from "@/doc/service";
import { SCANS } from "@/doc/samples";
import { addTo } from "./AddDialog";
import { asking, askNew, choices, findModels } from "./ask";
import { command, run } from "./commands";
import { door } from "./door";
import { useAccount } from "./credits";
import { TAKES } from "./files";
import { endGuide, startGuide } from "./guide";
import { useUi } from "./hooks";
import { SketchIcon } from "./icons";
import { Make } from "./Make";
import { PhotoKey } from "./Model";
import { prefs } from "./prefs";
import { small } from "./small";
import { Store, useStore } from "./store";
import { studio } from "./studio";

export type Way = "draw" | "ask" | "model";
/** Which one lies open on a phone. Null until somebody picks: asking, where it can be asked. */
export const way = new Store<{ open: Way | null }>({ open: null });
const WAYS = [{ id: "draw", label: "Draw It Yourself", icon: PencilRuler }, { id: "ask", label: ONLINE ? "Ask IDA or ORA" : "Ask in Words", icon: MessageSquarePlus }, { id: "model", label: "3D Model or File", icon: Box }] as const;

export function Begin() {
  const open = useStore(way, (state) => state.open) ?? "draw", phone = useStore(small, (state) => state.on), lies = (id: Way) => `way${open === id ? " open" : ""}`;
  return (
    <>
      <h1 className="begin-head">What do you want to make?</h1>
      {phone && <div className="way-keys" role="radiogroup" aria-label="How to begin">{WAYS.map(({ id, label, icon: Icon }) => <button key={id} type="button" role="radio" aria-checked={open === id} onClick={() => way.set({ open: id })}><Icon size={24} aria-hidden /><span>{label}</span></button>)}</div>}
      <div className="begin">
        <Draw className={lies("draw")} />
        {ONLINE ? <Make className={lies("ask")} /> : <OwnModel className={lies("ask")} />}
        <Model className={lies("model")} />
      </div>
    </>
  );
}

/** A new project, and in it the thing that was pressed. */
const start = async (then?: () => void) => { endGuide(); await studio.newProject(); if (studio.session) then?.(); };
/** Onto the workplane, where the shapes lie. The first time the guide goes along. */
export const begin = async () => { if (prefs.get().toured) return start(() => { if (small.get().on) addTo("Shapes"); }); startGuide(); await studio.newProject("first-part"); };

function Draw({ className }: { className: string }) {
  return (
    <section className={className} aria-labelledby="draw">
      <h2 id="draw">Draw It Yourself</h2>
      <p>Free, and no AI. Pull in shapes, cut holes, change every size.</p>
      <div className="shown-shapes" aria-hidden>{["box", "cylinder", "wedge", "sphere", "tube"].map((name) => <img key={name} src={`/assets/add/shapes/${name}.webp`} alt="" width={96} height={72} />)}</div>
      <button type="button" className="button go main" onClick={() => void begin()}><Shapes size={20} aria-hidden />Start Drawing</button>
      <div className="choices">
        <button type="button" onClick={() => void start(() => run(command("sketch")!))}><SketchIcon size={24} />A Sketch</button>
        <button type="button" onClick={() => void start(() => addTo("Makers"))}><Shapes size={24} aria-hidden />A Maker<small>Set its sizes</small></button>
        <button type="button" onClick={() => void start(() => addTo("All"))}><Nut size={24} aria-hidden />The Library<small>Screws and parts</small></button>
        <button type="button" onClick={() => { startGuide(); void studio.newProject("first-part"); }}><Footprints size={24} aria-hidden />Show Me How<small>Your first part</small></button>
      </div>
    </section>
  );
}

/** In the installed app: a model of the person's own, on this computer or with their key. */
function OwnModel({ className }: { className: string }) {
  const state = useStore(asking, (all) => all), { text, models, running } = state, ready = choices(state).length > 0;
  useEffect(() => { void findModels(); }, []);
  return (
    <section className={className} aria-labelledby="own">
      <h2 id="own">Ask in Words</h2>
      <p>A model on this computer, or one with your own key, builds it.</p>
      <textarea aria-labelledby="own" placeholder="A bracket for a 25 mm pipe, to screw on a wall, 5 mm thick" value={text} readOnly={running !== null} onChange={(event) => asking.set({ text: event.target.value })} />
      {models && !ready && <p>No model is set up yet. Everything else works without one.</p>}
      <button type="button" className="button go" disabled={!models || (ready && (!text.trim() || running !== null))} onClick={() => void askNew(ready)}>{ready || !models ? <><Sparkles size={20} aria-hidden />Make It</> : "Set Up a Model"}</button>
    </section>
  );
}

function Model({ className }: { className: string }) {
  const input = useRef<HTMLInputElement>(null), [over, setOver] = useState(false), busy = useUi((ui) => ui.busy), has = useAccount(), asked = useStore(door, (state) => state.slot) === "file", place = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (asked) place.current?.focus(); }, [asked]);
  return (
    <section className={`${className} open-file`} aria-labelledby="open-file">
      <h2 id="open-file">Make or Open a 3D Model</h2>
      <p>Cut it, size it, hollow it, fix it, put a name on it.</p>
      <button ref={place} type="button" className={`drop${over ? " over" : ""}${asked ? " asked" : ""}`} disabled={busy !== null} onClick={() => input.current?.click()} onDragOver={(event) => { event.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(event) => { event.preventDefault(); event.stopPropagation(); setOver(false); const files = [...event.dataTransfer.files]; if (files.length) void studio.openFiles(files); }}>
        <FileInput size={26} aria-hidden />
        <b>Open a File</b>
        <small>STL, 3MF, STEP, OBJ or GLB</small>
      </button>
      <input ref={input} type="file" hidden multiple accept={TAKES.join(",")} onChange={(event) => { const files = [...(event.target.files ?? [])]; event.target.value = ""; if (files.length) void studio.openFiles(files); }} />
      <div className="choices">
        <PhotoKey>{has ? <small>For credits</small> : <small>On 3d3d.ca</small>}</PhotoKey>
        {ONLINE && <button type="button" disabled={busy !== null} onClick={() => studio.ui.set({ dialog: "things" })}><FolderHeart size={24} aria-hidden />My 3D Models<small>Made on 3D3D</small></button>}
      </div>
      <div className="try"><span>Or try one of ours</span>{SCANS.map((scan) => <button key={scan.id} type="button" title={scan.about} disabled={busy !== null} onClick={() => void studio.openScan(scan)}><img src={`/assets/samples/${scan.id}.webp`} alt="" width={96} height={72} />{scan.label}</button>)}</div>
    </section>
  );
}
