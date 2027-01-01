// What is picked, and what can be done with it: its name, its sizes to type over, its tools as keys, its look. With nothing
// picked it is the project. It lies over the right side of the view and is no taller than what it says.

import { useState } from "react";
import { Box, ChevronDown, Share2, SlidersHorizontal, SquareDashed } from "lucide-react";
import { byScript, describe, featureName, makesShape, paramsOf, readParam, writeParam, type Param } from "@/doc/shapes";
import type { Body, Edge, Feature, Vec3 } from "@/doc/types";
import { Choice, LengthBox, NumberBox, ParamRow, Segments } from "./controls";
import { editFeature } from "./edit";
import { grip } from "./grip";
import { Lost, ScriptSizes } from "./ScriptSizes";
import { useSnapshot, useUi } from "./hooks";
import { ONLINE } from "@/doc/service";
import { MadeBy } from "./MakerDialog";
import { changeSizes, makerOf, makers } from "./makers";
import { MATERIALS, weight } from "./materials";
import { ScanFacts } from "./Scanned";
import { prefs } from "./prefs";
import { useStore } from "./store";
import { Sketch } from "@/tools/Sketch";
import { BigKeys, keysOf, sideKeys } from "./SideKeys";
import { small } from "./small";
import { studio, type Pick } from "./studio";
import { pickName } from "./ToolView";
import { Picture } from "./Tree";
import { formatLength, formatVolume } from "./units";

const COLORS = ["#d41820", "#d0662a", "#e0a020", "#3aa35c", "#1fa3a3", "#2f7fd6", "#8a5cd0", "#d65a9a", "#e8eaed", "#9aa3af", "#565e6b", "#23272e"];

export function Inspector() {
  const { doc, entries, past } = useSnapshot(), { selection, step } = useUi((ui) => ui), phone = useStore(small, (state) => state.on);
  const bodies = doc.bodies.filter((body) => selection.some((pick) => pick.body === body.id));
  const body = bodies.length === 1 ? bodies[0] : null, entry = body && entries.get(body.id);
  const feature = step ? body?.features?.find((item) => item.id === step) : undefined;
  const parts = selection.filter((pick) => pick.kind !== "body"), [part] = parts;
  const several = parts.length > 1 ? `${parts.length} ${{ face: "sides", edge: "edges", point: "corners", body: "" }[part.kind]}` : null;
  return (
    <aside className="side right look" aria-label="Inspector">
      <header className="side-head"><h2>{!bodies.length ? "Project" : !body ? `${bodies.length} bodies` : several ?? (part ? pickName(part) : feature ? featureName(feature, studio.parts) : body.name)}</h2></header>
      <div className="side-body padded" key={body ? `${body.id}/${step ?? ""}/${parts.length}` : "none"}>
        {!bodies.length && <ProjectFacts />}
        {bodies.length > 1 && <Several bodies={bodies} />}
        {body && entry && part && <Part body={body} part={part} many={parts.length > 1} edge={entry.edges.find((edge) => part.kind === "edge" && edge.id === part.id)} phone={phone} />}
        {body && entry && part && !phone && <Look body={body} frozen={past !== null} />}
        {body && entry && !part && (feature ? <StepFacts body={body} feature={feature} frozen={past !== null || body.locked} /> : <BodyFacts body={body} frozen={past !== null} phone={phone} />)}
      </div>
    </aside>
  );
}

export const Fact = ({ name, children }: { name: string; children: React.ReactNode }) => <div className="fact"><dt>{name}</dt><dd>{children}</dd></div>;

export function Material() {
  const { material } = useStore(prefs, (state) => state);
  return <Choice label="Material" value={material} options={MATERIALS.map(({ name }) => ({ value: name, label: name }))} set={(name) => prefs.set({ material: name })} />;
}
/** What it is made of, and what that weighs. */
function MadeOf({ volume }: { volume: number }) {
  const { material } = useStore(prefs, (state) => state);
  return <div className="made-of"><Material /><output aria-label="Weight, solid" title={`${formatVolume(volume)}, solid all through`}>{weight(volume, material)}</output></div>;
}

const SHOWN = 8;
function ProjectFacts() {
  const { doc, entries } = useSnapshot();
  const volume = doc.bodies.reduce((sum, body) => sum + (body.hole ? 0 : entries.get(body.id)?.measured.volume ?? 0), 0);
  if (!doc.bodies.length) return <p className="empty">Pull a shape onto the workplane. What you can do with it shows here.</p>;
  return (
    <>
      <div className="parts">{doc.bodies.slice(0, SHOWN).map((body) => <button key={body.id} type="button" aria-label={`Pick ${body.name}`} title={body.name} onClick={() => studio.select(studio.whole(body.id))}><Picture body={body} /></button>)}{doc.bodies.length > SHOWN && <span>and {doc.bodies.length - SHOWN} more</span>}</div>
      <MadeOf volume={volume} />
      <BigKeys keys={keysOf("check", "print")} className="two" />
    </>
  );
}

function Several({ bodies }: { bodies: Body[] }) {
  const { entries } = useSnapshot();
  const volume = bodies.reduce((sum, body) => sum + (entries.get(body.id)?.measured.volume ?? 0), 0), holes = bodies.filter((body) => body.hole).length;
  if (holes && holes < bodies.length) return <BigKeys keys={keysOf("align", "duplicate", "mirror", "group", "hide", "delete")} />; // Cut It Out stands under the part
  return <><BigKeys keys={keysOf("combine", "overlap", "align", bodies.every((body) => body.group && body.group === bodies[0].group) ? "ungroup" : "group", "duplicate", "delete")} /><MadeOf volume={volume} /></>;
}

/** A side, an edge or a corner. Its size is beside it in the view, and the rest of its facts are in Measure. */
function Part({ body, part, many, edge, phone }: { body: Body; part: Pick; many: boolean; edge?: Edge; phone: boolean }) {
  // On a computer the card has the round, the bevel and the pull already.
  const first = part.kind === "edge" ? (phone ? ["fillet", "chamfer"] : []) : part.kind === "face" && phone ? ["pushpull"] : [];
  const keys = many ? keysOf(...({ edge: ["fillet", "chamfer"], point: ["reshape"], face: ["draft"] }[part.kind as "edge"])) : part.kind === "face" ? [...keysOf(...first), ...sideKeys(part), ...keysOf("measure")] : keysOf(...first, ["reshape", part.kind === "point" ? "Move Corner" : "Move Edge"], "measure");
  const card = new Set(useStore(grip, (state) => state.tool)?.keys().map(({ label }) => label)); // what stands there already
  if (body.locked) return <p className="empty">This body is locked. Unlock it in the list to change it.</p>;
  return <>{phone && edge && <dl><Fact name="Length">{formatLength(edge.length)}</Fact></dl>}<BigKeys keys={phone ? keys : keys.filter(({ label }) => !card.has(label))} /></>;
}

function BodyFacts({ body, frozen, phone }: { body: Body; frozen: boolean; phone: boolean }) {
  const { entries } = useSnapshot(), entry = entries.get(body.id);
  const maker = useStore(makers, (state) => state.list) && makerOf(body);
  if (!entry) return null;
  const locked = frozen || body.locked, set = studio.sizeSetter(body.id), { pos, rot } = body.transform;
  const only = body.features?.length === 1 ? body.features[0] : null;
  const move = (key: "pos" | "rot", axis: number, value: number) => void studio.moveBody(body.id, { ...body.transform, [key]: body.transform[key].map((old, i) => (i === axis ? value : old)) as Vec3 }, `Moved ${body.name}`);
  return (
    <>
      {entry.mesh && <ScanFacts body={body} mesh={entry.mesh} frozen={locked} />}
      {entry.degraded && <section><p className="warn" role="note">{entry.degraded}</p></section>}
      <section>
        <div className="triple">{["Width", "Depth", "Height"].map((name, i) => {
          const change = set?.(i as 0 | 1 | 2), size = entry.measured.size[i];
          return <div key={name}><span>{name}</span>{change ? <LengthBox label={name} mm={size} min={0.01} set={(mm) => change(`${mm}mm`)} /> : <output aria-label={name}>{formatLength(size)}</output>}</div>;
        })}</div>
        {only && only.type !== "script" && <Params body={body} feature={only} frozen={locked} skipBox />}
        {only && <Reopen body={body} feature={only} frozen={locked} />}
        {!maker && (only ? ["script", "group"].includes(only.type) : body.kind === "script") && <ScriptSizes body={body} step={only?.id} frozen={locked} above />}
        {(maker || (body.maker && byScript(body))) && <button type="button" className="button main" disabled={locked} onClick={() => void changeSizes(body)}><SlidersHorizontal size={16} aria-hidden />Change sizes</button>}
        {body.maker && <MadeBy made={body.maker} />}
        {ONLINE && byScript(body) && !body.maker && <button type="button" className="button" onClick={() => studio.ui.set({ dialog: "share" })}><Share2 size={16} aria-hidden />Make a Maker of It</button>}
      </section>
      {!phone && !entry.mesh && <BigKeys keys={body.hole ? keysOf("move", "align", "duplicate", "mirror", "pattern", "drop") : keysOf("move", "combine", "mirror", "pattern", "split", "drop")} />}
      <Look body={body} frozen={frozen} whole />
      <Fold name="Place" open={phone}>
        <div className="triple">{["X", "Y", "Z"].map((name, i) => <div key={name}><span className={`axis-${name}`}>{name}</span><LengthBox label={`Position ${name}`} mm={pos[i]} disabled={locked} set={(value) => move("pos", i, value)} /></div>)}</div>
        <div className="triple">{["X", "Y", "Z"].map((name, i) => <div key={name}><span className={`axis-${name}`}>Turn {name}</span><NumberBox label={`Turn about ${name}`} value={rot[i]} unit="°" step={5} disabled={locked} set={(value) => move("rot", i, value)} /></div>)}</div>
      </Fold>
    </>
  );
}

function Fold({ name, open: first = false, children }: { name: string; open?: boolean; children: React.ReactNode }) {
  const [open, setOpen] = useState(first);
  return <section className="fold"><button type="button" aria-expanded={open} onClick={() => setOpen(!open)}><h3>{name}</h3><ChevronDown size={16} aria-hidden /></button>{open && children}</section>;
}

/** Its colour, what it is made of, and for the whole body the way to a hole and back. */
function Look({ body, frozen, whole }: { body: Body; frozen: boolean; /** The body is picked, not a side or an edge of it. */ whole?: boolean }) {
  const { entries } = useSnapshot(), [open, setOpen] = useState(false), phone = useStore(small, (state) => state.on), locked = frozen || body.locked, colour = body.color.toLowerCase();
  const paint = (color: string) => { setOpen(false); void studio.op({ op: "body.update", body: body.id, args: { color }, label: `Coloured ${body.name}` }); };
  const palette = (
    <div className="colors" role="radiogroup" aria-label="Colour">{COLORS.map((color) => <button key={color} type="button" role="radio" aria-checked={color === colour} aria-label={color} disabled={frozen} style={{ background: color }} onClick={() => paint(color)} />)}
      <label className="any-color" title="Another colour" style={{ background: COLORS.includes(colour) ? undefined : body.color }}><input type="color" aria-label="Another colour" value={body.color} disabled={frozen} onChange={(event) => pickColor(body, event.target.value)} /></label></div>
  );
  return (
    <section>
      {whole && <button type="button" className="button" disabled={locked} onClick={() => void studio.setHole([body], !body.hole)}>{body.hole ? <Box size={16} aria-hidden /> : <SquareDashed size={16} aria-hidden />}{body.hole ? "Make It Solid" : "Make It a Hole"}</button>}
      {!body.hole && <>
        <div className="painted">{!phone && <button type="button" className="paint" aria-label="Colour" aria-expanded={open} title="Its colour" disabled={frozen} style={{ background: body.color }} onClick={() => setOpen(!open)} />}<MadeOf volume={entries.get(body.id)?.measured.volume ?? 0} /></div>
        {(open || phone) && palette}
      </>}
    </section>
  );
}

/** The colour picker reports every shade it is dragged over. Only where it comes to rest is one change. */
let resting = 0;
function pickColor(body: Body, color: string) {
  window.clearTimeout(resting);
  studio.views.get(body.id)?.surface.material.color.set(color);
  studio.stage?.invalidate();
  resting = window.setTimeout(() => void studio.op({ op: "body.update", body: body.id, args: { color }, label: `Coloured ${body.name}` }), 400);
}

function Params({ body, feature, frozen, skipBox }: { body: Body; feature: Feature; frozen: boolean; skipBox?: boolean }) {
  const about = describe(feature.type, studio.parts);
  const params = paramsOf(feature, about?.params ?? []).filter((param) => !(skipBox && (/^size\./.test(param.key) || ["cylinder", "sphere", "half_sphere"].includes(feature.type))));
  const set = (param: Param, value: number | string | boolean) => void studio.updateFeature(body.id, feature.id, { params: writeParam(feature.params, param, value) }, `Changed ${param.label.toLowerCase()} of ${featureName(feature, studio.parts)}`);
  return <>{params.map((param) => <ParamRow key={param.key} param={param} value={readParam(feature.params, param)} disabled={frozen} set={(value) => set(param, value)} />)}</>;
}

const CAN_EDIT = new Set(["pushpull", "fillet", "chamfer", "shell", "hole", "sketch", "text", "trim", "draft", "reshape"]);

/** Opens the tool that made a step again, on the part. */
function Reopen({ body, feature, frozen }: { body: Body; feature: Feature; frozen: boolean }) {
  const first = body.features?.[0]?.id === feature.id;
  return (CAN_EDIT.has(feature.type) || ((feature.type === "loft" || feature.type === "sweep") && Sketch.knows(feature))) && !(first && feature.type === "text") ? <button type="button" className="button" disabled={frozen} onClick={() => editFeature(body, feature)}>Change on the part</button> : null;
}

function StepFacts({ body, feature, frozen }: { body: Body; feature: Feature; frozen: boolean }) {
  const first = body.features?.[0]?.id === feature.id;
  const pos = feature.transform?.pos ?? [0, 0, 0];
  return (
    <>
      {feature.lost && <Lost body={body} feature={feature} frozen={frozen} />}
      <section>
        {["script", "group"].includes(feature.type) && <ScriptSizes body={body} step={feature.id} frozen={frozen} />}
        {feature.type !== "script" && <Params body={body} feature={feature} frozen={frozen} />}
        <Reopen body={body} feature={feature} frozen={frozen} />
      </section>
      {makesShape(feature) && feature.type !== "script" && <section>
        <h3>Place in {body.name}</h3>
        <div className="triple">{["X", "Y", "Z"].map((name, i) => <div key={name}><span className={`axis-${name}`}>{name}</span><LengthBox label={`Position ${name}`} mm={pos[i]} disabled={frozen} set={(value) => void studio.updateFeature(body.id, feature.id, { transform: { pos: pos.map((old, k) => (k === i ? value : old)) as Vec3 } }, `Moved ${featureName(feature, studio.parts)}`)} /></div>)}</div>
        {!first && feature.type !== "hole" && <Segments label="What it does" value={feature.mode ?? "add"} options={feature.type === "text" ? [{ value: "cut", label: "Engraved" }, { value: "add", label: "Raised" }] : [{ value: "add", label: "Adds" }, { value: "cut", label: "Cuts" }, { value: "intersect", label: "Overlap" }]} set={(mode) => void studio.updateFeature(body.id, feature.id, { mode })} />}
      </section>}
    </>
  );
}
