// The sketch on screen: the drawing tools and what the drawing still needs in the right panel, and the boxes for typing
// a size beside the pointer.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Circle, FlipHorizontal2, LayoutGrid, Hexagon, ImagePlus, MousePointer2, PenTool, Pentagon, RectangleHorizontal, Ruler, Scissors, Slash, Spline, X } from "lucide-react";
import * as THREE from "three";
import { Sketch, type Doing } from "@/tools/Sketch";
import { SIGNS, sizeName, sizeText } from "@/tools/sketchScene";
import { ASKS, cornerOf, type Shape } from "@/sketch/laid";
import { measure, type Rule } from "@/sketch/model";
import { IconButton, NumberBox, Switch } from "./controls";
import { ArcIcon, Circle3Icon, EllipseIcon, ExtendIcon, FilletIcon, HelperIcon, MiddleIcon, OffsetIcon, PointIcon, SlotIcon, TangentIcon } from "./icons";
import { pickFile } from "./files";
import { useSnapshot, useUi } from "./hooks";
import { small, tap } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";
import { under } from "./under";
import { Dials, type Turn } from "./Dial";
import { ToolPanel } from "./ToolView";
import { formatLength, parseLength, parseNumber } from "./units";
import { view } from "./Viewport";

type Row = { id: Doing; label: string; key: string; icon: React.ComponentType<{ size?: number }> };
const DRAW: Row[] = [
  { id: "line", label: "Line", key: "L", icon: Slash }, { id: "rectangle", label: "Rectangle", key: "R", icon: RectangleHorizontal }, { id: "middle", label: "From Middle", key: "W", icon: MiddleIcon }, { id: "circle", label: "Circle", key: "C", icon: Circle },
  { id: "circle3", label: "3-Point Circle", key: "K", icon: Circle3Icon }, { id: "arc", label: "Arc", key: "A", icon: ArcIcon }, { id: "tangent", label: "Tangent Arc", key: "G", icon: TangentIcon }, { id: "ellipse", label: "Ellipse", key: "N", icon: EllipseIcon },
  { id: "slot", label: "Slot", key: "S", icon: SlotIcon }, { id: "polygon", label: "Polygon", key: "P", icon: Hexagon }, { id: "spline", label: "Curve", key: "B", icon: Spline }, { id: "point", label: "Point", key: "I", icon: PointIcon },
];
const CHANGE: Row[] = [
  { id: "select", label: "Select", key: "V", icon: MousePointer2 }, { id: "size", label: "Size", key: "D", icon: Ruler }, { id: "trim", label: "Trim", key: "T", icon: Scissors }, { id: "extend", label: "Extend", key: "E", icon: ExtendIcon },
  { id: "round", label: "Round", key: "F", icon: FilletIcon }, { id: "offset", label: "Offset", key: "O", icon: OffsetIcon }, { id: "mirror", label: "Mirror", key: "M", icon: FlipHorizontal2 },
];

export function SketchPanel({ tool }: { tool: Sketch }) {
  useUi((ui) => ui.toolTick);
  return tool.phase === "draw" ? <Drawing tool={tool} /> : tool.phase === "raise" ? <ToolPanel tool={tool} /> : <Place tool={tool} />;
}

const Head = ({ title }: { title: string }) => <header className="side-head"><h2>{title}</h2><IconButton small label="Cancel Sketch" icon={X} onClick={() => studio.closeTool()} /></header>;

function Place({ tool }: { tool: Sketch }) {
  return (
    <aside className="side right" aria-label="Sketch">
      <Head title={tool.title} />
      <div className="side-body padded"><section><p>{tool.way === "loft" ? "Where should the first outline lie?" : tool.way === "sweep" ? "Where should the line to follow lie?" : "Where should the drawing lie?"}</p><p className="help">{tap("Click a flat face of a body, and what you draw is added to that body or cut out of it.")}</p><button type="button" className="button" onClick={() => tool.onGround()}>Draw on the workplane</button></section></div>
      <footer className="side-foot"><button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button></footer>
    </aside>
  );
}

function Drawing({ tool }: { tool: Sketch }) {
  useSnapshot();
  const { outline, free, drawing, doing, offers, picked, options, empty } = tool, sizes = tool.sizes();
  const pads = (rows: Row[]) => <div className="pads">{rows.map(({ id, label, key, icon: Icon }) => <button key={id} type="button" className={`pad${doing === id ? " on" : ""}`} data-doing={id} aria-pressed={doing === id} title={`${label} (${key})`} onClick={() => { tool.choose(id); if (phone) studio.ui.set({ panels: false }); }}><Icon size={phone ? 24 : 18} /><span>{label}</span></button>)}</div>;
  const { on: phone, numbers: typed } = useStore(small, (state) => state), numbers = phone && typed;
  const line = picked.some((id) => drawing.curves[id] && !drawing.curves[id].fixed), round = doing === "polygon", ties = tool.ties(), going = tool.way === "sweep" && !tool.onSecond;
  return (
    <aside className="side right" aria-label="Sketch">
      <Head title={tool.onSecond ? (tool.way === "loft" ? "The Other End" : "What Goes Along It") : tool.edit ? `Change the ${tool.title}` : tool.title} />
      <div className="side-body padded">
        {phone && <button type="button" className="button" onClick={() => { small.set({ numbers: !numbers }); studio.ui.set({ panels: false }); tool.choose(numbers ? "rectangle" : "select"); }}>{numbers ? "Draw with a Finger" : "Type the Sizes"}</button>}
        {!numbers && <section>
          <h3>Draw</h3>{pads(DRAW)}
          {round && <div className="row"><label>Sides</label><NumberBox label="Sides" value={options.sides} whole min={3} max={40} set={(sides) => tool.setOptions({ sides })} /></div>}
          <div className="row"><label htmlFor="helper-lines">Construction lines</label><Switch id="helper-lines" label="Construction lines" on={options.helper} set={(helper) => tool.setOptions({ helper })} />{options.helper && <p className="help">What you draw now is dashed. It is there to draw by, and never cuts or adds anything.</p>}</div>
        </section>}
        {!numbers && <section><h3>Change</h3>{pads(CHANGE)}</section>}
        {picked.length > 0 && (offers.length > 0 || line) && (
          <section>
            <h3>{picked.length > 1 ? `Tie the ${picked.length} together` : "The pick"}</h3>
            <div className="ties">
              {offers.map((offer) => <button key={offer.label} type="button" className="tie" title={offer.about} onClick={() => tool.accept(offer)}>{offer.label}</button>)}
              {line && <button type="button" className="tie" title="A line to draw by, which is no part of the outline (X)" onClick={() => tool.helper()}><HelperIcon size={14} />{picked.every((id) => !drawing.curves[id] || drawing.curves[id].helper) ? "Real Line" : "Construction Line"}</button>}
              <button type="button" className="tie" title="Take away what is picked (Delete)" onClick={() => tool.drop()}>Delete</button>
            </div>
          </section>
        )}
        <section>
          <h3>Sizes</h3>
          <p className={`sketch-state${free.left && !empty ? " open" : ""}`} data-missing={free.left}><Pentagon size={14} aria-hidden />{tool.status()}</p>
          {free.left > 0 && !empty && <button type="button" className="button small" title="Set what is still loose to what it measures now" onClick={() => tool.fill()}>Add the missing sizes</button>}
          {sizes.length > 0 && <ul className="picks size-list">{sizes.map(({ id, rule }) => <li key={id} className={picked.includes(id) ? "on" : ""}><SizeRow tool={tool} id={id} name={sizeName(drawing, rule)} text={sizeText(rule, measure(drawing, rule))} angle={rule.kind === "angle"} set={(value) => tool.setSize(rule, value, id)} /></li>)}</ul>}
        </section>
        {ties.length > 0 && (
          <details className="ties-list">
            <summary>Rules ({ties.length})</summary>
            <ul className="picks">{ties.map(({ id, rule }) => <li key={id} className={picked.includes(id) ? "on" : ""}><button type="button" onClick={() => tool.show(id)}><span aria-hidden className="tie-sign">{SIGNS[rule.kind]?.[0]}</span>{SIGNS[rule.kind]?.[1] ?? rule.kind}{about(tool, rule)}</button><IconButton small label={`Take away ${(SIGNS[rule.kind]?.[1] ?? rule.kind).toLowerCase()}`} icon={X} onClick={() => tool.dropRule(id)} /></li>)}</ul>
          </details>
        )}
        {!numbers && <section><h3>From a File</h3><p className="help">A logo or a drawing from Illustrator, Inkscape or Figma, saved as SVG.</p><button type="button" className="button" onClick={() => pickFile([".svg"])}><PenTool size={16} aria-hidden />Open an SVG</button></section>}
        {!numbers && !tool.onSecond && <Picture tool={tool} />}
      </div>
      {outline.gap && !tool.going && !going && (
        <div className="problem gap" role="alert">
          <p>The outline is open. The two ringed ends are {formatLength(outline.gap.size)} apart.</p>
          <button type="button" className="button small" onClick={() => tool.closeGap()}>Close the gap</button>
          {!tool.edit && !tool.onSecond && tool.path && <button type="button" className="button small" title="Take a round bar, a tube or an outline along this line" onClick={() => tool.followIt()}>Sweep along It</button>}
        </div>
      )}
      {!phone && <footer className="side-foot">
        {tool.onSecond ? <button type="button" className="button" onClick={() => tool.leaveSecond(false)}>Back</button> : <button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button>}
        {tool.edit && !tool.onSecond && <button type="button" className="button" disabled={!tool.enough} onClick={() => tool.raise()}>{tool.way === "loft" ? "Other End" : tool.way === "sweep" ? "Outline" : "Height"}</button>}
        <button type="button" className="button main" disabled={!tool.enough} onClick={() => { tool.finish(); if (tool.edit && !tool.onSecond) void tool.ok(); else tool.raise(); }}>{tool.onSecond ? "Done" : tool.edit ? "Save" : tool.way === "loft" || tool.way === "sweep" ? "Next" : "Extrude"}</button>
      </footer>}
    </aside>
  );
}

/** Which things a rule is about, when that is not plain from its name. */
function about(tool: Sketch, { kind, on }: Rule) {
  const { curves } = tool.drawing, name = (id: string) => (id === "ax" ? "the X axis" : id === "ay" ? "the Y axis" : curves[id] ? (curves[id].fixed ? "an edge of the part" : curves[id].kind === "line" ? "a line" : curves[id].kind === "spline" ? "a curve" : `${/^[aeiou]/.test(curves[id].kind) ? "an" : "a"} ${curves[id].kind}`) : "a point");
  const named = [...new Set(on.map(name))].filter((one) => one !== "a point");
  return kind === "level" || kind === "upright" || !named.length ? "" : `: ${named.join(", ")}`;
}

/** A photo or a scan under the drawing. One known length sets its scale. */
function Picture({ tool }: { tool: Sketch }) {
  const { picture, doing } = tool, file = useRef<HTMLInputElement>(null);
  const take = async (from: File | undefined) => {
    if (!from) return;
    try { tool.setPicture(await under.read(from)); tool.look(); tool.choose("scale"); } catch { studio.setNudge("That file is no picture this browser can read. Try a JPG or a PNG."); }
  };
  return (
    <section>
      <h3>Picture Underneath</h3>
      <input ref={file} type="file" accept="image/*" hidden onChange={(event) => { void take(event.target.files?.[0]); event.target.value = ""; }} />
      {!picture ? <><p className="help">Draw over a photo or a scan at its real size.</p><button type="button" className="button" onClick={() => file.current?.click()}><ImagePlus size={16} aria-hidden />Add a Picture</button></> : <>
        <p className="help">{doing === "scale" ? "Click both ends of something you know the length of, then type that length." : `The picture is ${formatLength(picture.width)} wide.`}</p>
        <div className="ties">
          <button type="button" className={`tie${doing === "scale" ? " on" : ""}`} aria-pressed={doing === "scale"} onClick={() => tool.choose("scale")}>Set Its Size</button>
          <button type="button" className={`tie${doing === "centre" ? " on" : ""}`} aria-pressed={doing === "centre"} onClick={() => tool.choose("centre")}>Set Its Middle</button>
          <button type="button" className="tie" onClick={() => file.current?.click()}>Another One</button>
          <button type="button" className="tie" onClick={() => { tool.setPicture(null); tool.choose("select"); }}>Take It Away</button>
        </div>
      </>}
    </section>
  );
}

function SizeRow({ tool, id, name, text, angle, set }: { tool: Sketch; id: string; name: string; text: string; angle: boolean; set: (value: number) => boolean }) {
  const [typed, setTyped] = useState<string | null>(null), plain = text.replace(/^[ØR] /, "");
  const take = () => { if (typed === null) return; const value = angle ? parseNumber(typed) : parseLength(typed); if (value !== null) set(value); setTyped(null); };
  return (
    <>
      <span>{name}</span>
      <input className="box" aria-label={`${name} ${text}`} value={typed ?? plain} onFocus={(event) => { setTyped(plain); requestAnimationFrame(() => event.target.select?.()); }} onChange={(event) => setTyped(event.target.value)} onBlur={take} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); } else if (event.key === "Escape") { event.stopPropagation(); setTyped(null); event.currentTarget.blur(); } }} />
      <IconButton small label={`Take away ${name.toLowerCase()} ${plain}`} icon={X} onClick={() => tool.dropRule(id)} />
    </>
  );
}

/** The boxes beside the pointer. Digits go to the first one, Tab to the next, Enter takes them. */
export function SketchBoxes() {
  const tool = useUi((ui) => ui.tool);
  return tool instanceof Sketch ? <Boxes key={tool.title} tool={tool} /> : null;
}

function Boxes({ tool }: { tool: Sketch }) {
  const { fields, typed, at, name } = useStore(tool.asking, (state) => state), box = useRef<HTMLDivElement>(null);
  const [text, setText] = useState<Record<string, string>>({}), open = fields.length > 0, sizing = name !== "" && fields[0]?.key === "value";

  useLayoutEffect(() => {
    const hands = view.current, own = box.current;
    if (!hands || !own || !at) return;
    const place = () => {
      const spot = hands.stage.project(new THREE.Vector3(at.x, at.y, 0).applyMatrix4(tool.world)), { clientWidth: width, clientHeight: height } = hands.stage.host;
      const x = spot.x + 22 + own.offsetWidth > width - 8 ? spot.x - 22 - own.offsetWidth : spot.x + 22, y = Math.min(height - own.offsetHeight - 8, Math.max(8, spot.y + 18));
      own.style.transform = `translate(${Math.round(Math.max(8, x))}px, ${Math.round(y)}px)`;
    };
    place();
    return hands.stage.onFrame(place);
  }, [at, tool, open]);

  // What was typed belongs to the shape it was typed for.
  useEffect(() => { if (!Object.keys(typed).length) setText({}); }, [typed]);
  useEffect(() => { if (sizing) { const input = box.current?.querySelector("input"); input?.focus(); input?.select(); } else setText({}); }, [name, sizing]);
  useEffect(() => {
    if (!open) return;
    const type = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLElement && /^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName);
      if (typing || event.ctrlKey || event.metaKey || event.altKey || !(/^[-.,\d]$/.test(event.key) || event.key === "Tab")) return;
      event.stopPropagation();
      if (event.key === "Tab") event.preventDefault();
      box.current?.querySelector("input")?.focus();
    };
    window.addEventListener("keydown", type, true);
    return () => window.removeEventListener("keydown", type, true);
  }, [open]);

  if (!open) return null;
  const change = (key: string, unit: string, value: string) => {
    setText((now) => ({ ...now, [key]: value }));
    tool.type(key, value.trim() ? (unit === "°" ? parseNumber(value) : parseLength(value)) : null);
  };
  return (
    <div className="card boxes" ref={box} role="group" aria-label={sizing ? name : `Sizes of the ${name}`}>
      {fields.map(({ key, label, unit, value }) => (
        <label key={key}><span>{label}</span>
          <input className="box" inputMode="decimal" aria-label={label} value={text[key] ?? (unit === "°" ? `${Math.round(value * 10) / 10}°` : formatLength(value))}
            onFocus={(event) => event.target.select()} onChange={(event) => change(key, unit, event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") { event.preventDefault(); event.stopPropagation(); const own = event.currentTarget; tool.enter(); own.blur(); }
              else if (event.key === "Escape") { event.stopPropagation(); event.currentTarget.blur(); tool.key("Escape"); }
              else if (event.key === "Tab" && fields.length > 1) { event.preventDefault(); event.stopPropagation(); const all = [...(box.current?.querySelectorAll("input") ?? [])], step = event.shiftKey ? all.length - 1 : 1; all[(all.indexOf(event.currentTarget) + step) % all.length].focus(); }
              else if (fields.length === 1 && event.key === "Tab") event.preventDefault();
            }} />
        </label>
      ))}
    </div>
  );
}

const FEW = ["line", "rectangle", "circle", "arc", "select"].map((id) => [...DRAW, ...CHANGE].find((row) => row.id === id) as Row);
const SHAPES = ["rectangle", "circle", "slot", "polygon", "line"].map((id) => DRAW.find((row) => row.id === id) as Row);

/** Under the sheet on a phone: what to do now, the size at hand on the dial, and the tools that are used most. */
export function SketchBar({ tool }: { tool: Sketch }) {
  useUi((ui) => ui.toolTick);
  useSnapshot();
  const { fields, typed } = useStore(tool.asking, (state) => state), { numbers } = useStore(small, (state) => state), nudge = useUi((ui) => ui.nudge);
  const { drawing, doing, laying, picked, offers, outline } = tool, second = tool.onSecond, going = tool.way === "sweep" && !second;
  if (tool.phase === "place") return (
    <section className="dial" aria-label={tool.title}>
      <p className={`dial-line${nudge ? " nudge" : ""}`} role="status">{tap(nudge?.text ?? tool.prompt())}</p>
      <footer className="dial-foot"><button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button>{!tool.edit && <button type="button" className="button main" onClick={() => tool.onGround()}>Draw on the Workplane</button>}</footer>
    </section>
  );
  const shape = laying?.shape, size = shape ? null : tool.sizeAt, { face } = cornerOf(drawing), waits = !tool.loose && fields.length > 0 && (doing === "offset" || doing === "scale");
  const turns: Turn[] = shape ? [
    ...ASKS[shape.kind].map(({ key, label, unit, min }): Turn => ({ key, label, kind: unit === "°" ? "angle" : "length", value: shape.sizes[key] ?? 0, min: unit === "°" ? -360 : min, max: unit === "°" ? 360 : undefined, set: (value) => tool.lay({ ...shape, sizes: { ...shape.sizes, [key]: value } }) })),
    ...(shape.kind === "polygon" ? [{ key: "sides", label: "Sides", kind: "count", value: shape.sides, min: 3, max: 40, set: (sides) => tool.lay({ ...shape, sides }) } as Turn] : []),
    ...(["x", "y"] as const).map((way): Turn => ({ key: way, label: face ? (way === "x" ? "From the left edge" : "From the bottom edge") : way === "x" ? "Right of the middle" : "Up from the middle", kind: "length", value: shape[way], set: (far) => tool.lay({ ...shape, [way]: far }) })),
  ] : size ? [{ key: "size", label: sizeName(drawing, size), kind: size.kind === "angle" ? "angle" : "length", value: measure(drawing, size), min: size.kind === "across" || size.kind === "up" ? undefined : 0.01, draft: (value) => tool.trySize(size, value), set: (value) => tool.turnSize(size, value) }]
    : tool.loose || waits ? fields.map(({ key, label, unit, value, min }): Turn => ({ key, label, kind: unit === "°" ? "angle" : "length", value: typed[key] ?? value, min, set: (next) => tool.type(key, next) })) : [];
  const line = picked.some((id) => drawing.curves[id] && !drawing.curves[id].fixed), gap = outline.gap && !tool.going && !going && !picked.length && !tool.sizeAt;
  const row = numbers ? SHAPES : FEW.some(({ id }) => id === doing) ? FEW : [...FEW, [...DRAW, ...CHANGE].find(({ id }) => id === doing)].filter((one): one is Row => Boolean(one));
  return (
    <section className="dial" aria-label={tool.title}>
      <p className={`dial-line${nudge ? " nudge" : ""}`} role="status">{nudge ? tap(nudge.text) : gap && outline.gap ? `The outline is open. The two ringed ends are ${formatLength(outline.gap.size)} apart.` : doing === "select" && !picked.length && !numbers && !shape ? tool.status() : tap(tool.prompt())}</p>
      {gap && <div className="tool-keys"><button type="button" className="button" onClick={() => tool.closeGap()}>Close the Gap</button>{!tool.edit && !second && tool.path && <button type="button" className="button" onClick={() => tool.followIt()}>Sweep along It</button>}</div>}
      {picked.length > 0 && !tool.loose && (offers.length > 0 || line) && doing === "select" && <div className="tool-keys">
        {offers.map((offer) => <button key={offer.label} type="button" className="button" onClick={() => tool.accept(offer)}>{offer.label}</button>)}
        {line && <button type="button" className="button" onClick={() => tool.helper()}>{picked.every((id) => !drawing.curves[id] || drawing.curves[id].helper) ? "Real Line" : "Construction Line"}</button>}
        <button type="button" className="button" onClick={() => tool.drop()}>Delete</button>
      </div>}
      {shape && <div className="tool-keys"><button type="button" className="button" onClick={() => tool.again()}>One More</button><button type="button" className="button" onClick={() => tool.takeAway()}>Take It Away</button></div>}
      {turns.length > 0 && <Dials key={shape?.kind ?? size?.on.join() ?? doing} turns={turns} live={!size} />}
      <div className="dial-tools" role="group" aria-label="Draw">
        {row.map(({ id, label, icon: Icon }) => { const on = numbers ? shape?.kind === id : doing === id; return <button key={id} type="button" className={on ? "on" : ""} data-doing={id} aria-pressed={on} onClick={() => (numbers ? tool.lay(id as Shape) : tool.choose(id))}><Icon size={24} /><span>{label}</span></button>; })}
        <button type="button" onClick={() => studio.ui.set({ panels: true })}><LayoutGrid size={24} aria-hidden /><span>All</span></button>
      </div>
      <footer className="dial-foot">
        {second ? <button type="button" className="button" onClick={() => tool.leaveSecond(false)}>Back</button> : <button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button>}
        {tool.edit && !second && !waits && <button type="button" className="button" disabled={!tool.enough} onClick={() => tool.raise()}>{tool.way === "loft" ? "Other End" : tool.way === "sweep" ? "Outline" : "Height"}</button>}
        {waits ? <button type="button" className="button main" onClick={() => tool.enter()}>Set</button>
          : <button type="button" className="button main" disabled={!tool.enough} onClick={() => { tool.finish(); if (tool.edit && !second) void tool.ok(); else tool.raise(); }}>{second ? "Done" : tool.edit ? "Save" : "Next"}</button>}
      </footer>
    </section>
  );
}
